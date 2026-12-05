import gzip
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from software_factory.orchestration.log_reader import LogChunk, read_log


def line(i: int) -> str:
    return json.dumps({"ts": "t", "level": "INFO", "text": str(i)}) + "\n"


def gzip_and_unlink(path: str) -> None:
    """Igual ao `SessionLogWriter._gzip`: copia para `.gz` e apaga o `.jsonl`."""
    with open(path, "rb") as src, gzip.open(path + ".gz", "wb") as dst:
        shutil.copyfileobj(src, dst)
    Path(path).unlink()


def texts(chunk: LogChunk) -> list[str]:
    return [entry["text"] for entry in chunk.lines]


class ReadLogTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        other = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(other.cleanup)
        self.log_dir = tmp.name
        self.other_tmp = other.name
        (Path(self.log_dir) / "2026-12-05").mkdir()
        self.path = str(Path(self.log_dir) / "2026-12-05" / "k.jsonl")

    def write(self, text: str) -> None:
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(text)

    def test_limit_corta_e_continua(self):
        self.write("".join(line(i) for i in range(5)))
        first = read_log(self.log_dir, self.path, limit=2)
        self.assertEqual(texts(first), ["0", "1"])
        self.assertEqual(first.next_offset, len((line(0) + line(1)).encode()))
        second = read_log(self.log_dir, self.path, first.next_offset, limit=2)
        self.assertEqual(texts(second), ["2", "3"])
        third = read_log(self.log_dir, self.path, second.next_offset, limit=2)
        self.assertEqual(texts(third), ["4"])
        self.assertFalse(third.done)

    def test_limit_conta_so_linhas_validas(self):
        self.write(line(0) + "lixo\n" + line(1) + line(2))
        chunk = read_log(self.log_dir, self.path, limit=2)
        self.assertEqual(texts(chunk), ["0", "1"])
        rest = read_log(self.log_dir, self.path, chunk.next_offset, limit=2)
        self.assertEqual(texts(rest), ["2"])

    def test_limit_no_gz_done_so_no_fim(self):
        self.write("".join(line(i) for i in range(3)))
        gzip_and_unlink(self.path)
        first = read_log(self.log_dir, self.path, limit=2)
        self.assertEqual(texts(first), ["0", "1"])
        self.assertFalse(first.done)
        second = read_log(self.log_dir, self.path, first.next_offset, limit=2)
        self.assertEqual(texts(second), ["2"])
        self.assertTrue(second.done)

    def test_limit_no_gz_exato_fecha(self):
        self.write("".join(line(i) for i in range(2)))
        gzip_and_unlink(self.path)
        self.assertTrue(read_log(self.log_dir, self.path, limit=2).done)

    def test_partial_last_line_is_held_back(self):
        self.write(line(1) + '{"ts": "t", "lev')
        chunk = read_log(self.log_dir, self.path)
        self.assertEqual(texts(chunk), ["1"])
        self.assertEqual(chunk.next_offset, len(line(1).encode()))
        self.assertFalse(chunk.done)

    def test_offset_resumes_after_appends(self):
        self.write(line(1))
        first = read_log(self.log_dir, self.path)
        self.write(line(2))
        second = read_log(self.log_dir, self.path, first.next_offset)
        self.assertEqual(texts(second), ["2"])

    def test_switch_to_gz_keeps_offset(self):
        self.write(line(1))
        first = read_log(self.log_dir, self.path)
        self.write(line(2))
        gzip_and_unlink(self.path)
        second = read_log(self.log_dir, self.path, first.next_offset)
        self.assertEqual(texts(second), ["2"])
        self.assertTrue(second.done)

    def test_gz_path_from_db_reads_from_start(self):
        self.write(line(1))
        gzip_and_unlink(self.path)
        chunk = read_log(self.log_dir, self.path + ".gz")
        self.assertEqual(texts(chunk), ["1"])
        self.assertTrue(chunk.done)

    def test_invalid_json_line_is_skipped_but_counted_in_offset(self):
        self.write("not json\n" + line(1))
        chunk = read_log(self.log_dir, self.path)
        self.assertEqual(texts(chunk), ["1"])
        self.assertEqual(chunk.next_offset, len(("not json\n" + line(1)).encode()))

    def test_missing_file_is_empty_and_done(self):
        self.assertEqual(read_log(self.log_dir, self.path, 7), LogChunk([], 7, True))

    def test_offset_past_end_returns_empty(self):
        self.write(line(1))
        chunk = read_log(self.log_dir, self.path, 10_000)
        self.assertEqual((chunk.lines, chunk.next_offset), ([], 10_000))

    def test_negative_offset_rejected(self):
        with self.assertRaises(ValueError):
            read_log(self.log_dir, self.path, -1)

    def test_path_outside_log_dir_rejected(self):
        for bad in (os.path.join(self.log_dir, "..", "x.jsonl"), "/etc/passwd"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                read_log(self.log_dir, bad)

    def test_symlink_escaping_log_dir_rejected(self):
        outside = Path(self.other_tmp) / "s.jsonl"
        outside.write_text(line(1))
        link = Path(self.log_dir) / "2026-12-05" / "evil.jsonl"
        link.symlink_to(outside)
        with self.assertRaises(ValueError):
            read_log(self.log_dir, str(link))

    def test_gz_symlink_escaping_log_dir_rejected(self):
        outside = Path(self.other_tmp) / "s.jsonl"
        outside.write_text(line(1))
        gzip_and_unlink(str(outside))
        link = Path(self.log_dir) / "2026-12-05" / "evil.jsonl.gz"
        link.symlink_to(str(outside) + ".gz")
        with self.assertRaises(ValueError):
            read_log(self.log_dir, str(Path(self.log_dir) / "2026-12-05" / "evil.jsonl"))

    def test_jsonl_vanishing_between_check_and_open_falls_back_to_gz(self):
        self.write(line(1))
        real_open = open

        def gzip_then_open(file, *args, **kwargs):
            # O worker termina o gzip bem na hora em que o leitor abre o `.jsonl`.
            if str(file) == self.path and os.path.exists(self.path):
                gzip_and_unlink(self.path)
            return real_open(file, *args, **kwargs)

        with mock.patch(
            "software_factory.orchestration.log_reader.open", side_effect=gzip_then_open, create=True
        ):
            chunk = read_log(self.log_dir, self.path)
        self.assertEqual(texts(chunk), ["1"])
        self.assertTrue(chunk.done)

    def test_raw_jsonl_uses_same_reader(self):
        raw = str(Path(self.log_dir) / "2026-12-05" / "k.raw.jsonl")
        Path(raw).write_text(line(9))
        self.assertEqual(texts(read_log(self.log_dir, raw)), ["9"])


if __name__ == "__main__":
    unittest.main()
