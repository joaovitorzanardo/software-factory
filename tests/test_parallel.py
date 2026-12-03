import unittest

from tests.parallel import shard, test_ids


class TestShard(unittest.TestCase):
    def test_round_robin_keeps_every_id_once(self) -> None:
        ids = [f"t{i}" for i in range(10)]
        shards = shard(ids, 4)
        self.assertEqual(shards, [["t0", "t4", "t8"], ["t1", "t5", "t9"], ["t2", "t6"], ["t3", "t7"]])

    def test_drops_empty_shards(self) -> None:
        self.assertEqual(shard(["a", "b"], 4), [["a"], ["b"]])

    def test_at_least_one_process(self) -> None:
        self.assertEqual(shard(["a", "b"], 0), [["a", "b"]])


class TestTestIds(unittest.TestCase):
    def test_flattens_nested_suites(self) -> None:
        first = TestShard("test_drops_empty_shards")
        second = TestShard("test_at_least_one_process")
        suite = unittest.TestSuite([unittest.TestSuite([first]), second])
        self.assertEqual(test_ids(suite), [first.id(), second.id()])
        self.assertTrue(first.id().endswith("TestShard.test_drops_empty_shards"))


if __name__ == "__main__":
    unittest.main()
