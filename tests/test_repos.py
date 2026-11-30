import unittest

from software_factory.orchestration.repos import (
    FactoryConfigError,
    linked_repos,
    parse_factory_config,
    pick_repo,
    pin_url,
    pinned_repos,
    repo_from_url,
)


def _project(*urls: str) -> dict:
    return {"name": "Proj", "externalLinks": {"nodes": [{"url": u} for u in urls]}}


class TestPickRepo(unittest.TestCase):
    def test_pick_repo_pin_wins_over_project(self) -> None:
        pin = "https://github.com/acme/other/tree/factory/PER-1"
        repo, problem = pick_repo([pin], _project("https://github.com/acme/app"))
        self.assertEqual((repo, problem), ("acme/other", ""))

    def test_pick_repo_two_pins_is_problem(self) -> None:
        repo, problem = pick_repo(
            [
                "https://github.com/acme/a/tree/factory/PER-1",
                "https://github.com/acme/b/tree/factory/PER-1",
            ],
            None,
        )
        self.assertIsNone(repo)
        self.assertIn("mais de um repo", problem)

    def test_pick_repo_without_project_is_problem(self) -> None:
        repo, problem = pick_repo([], None)
        self.assertIsNone(repo)
        self.assertIn("não está em nenhum projeto", problem)

    def test_pick_repo_project_without_repo_link_is_problem(self) -> None:
        repo, problem = pick_repo([], _project("https://example.com"))
        self.assertIsNone(repo)
        self.assertIn("não tem link para um repo do GitHub", problem)

    def test_pick_repo_project_with_two_repos_is_problem(self) -> None:
        repo, problem = pick_repo(
            [], _project("https://github.com/acme/a", "https://github.com/acme/b")
        )
        self.assertIsNone(repo)
        self.assertIn("mais de um repo do GitHub", problem)

    def test_pick_repo_single_project_repo(self) -> None:
        self.assertEqual(
            pick_repo([], _project("https://github.com/acme/app")), ("acme/app", "")
        )


class TestRepoFromUrl(unittest.TestCase):
    def test_repo_from_url_variants(self) -> None:
        for url in (
            "https://github.com/acme/app",
            "https://github.com/acme/app/",
            "https://github.com/acme/app.git",
            "https://github.com/acme/app/tree/main",
            "http://www.github.com/acme/app",
            "https://GitHub.com/acme/app#readme",
        ):
            with self.subTest(url=url):
                self.assertEqual(repo_from_url(url), "acme/app")

    def test_repo_from_url_rejects(self) -> None:
        for url in (
            "https://github.com/acme",
            "https://github.com/orgs/acme/projects/1",
            "https://github.com/settings/apps",
            "https://gitlab.com/acme/app",
            "https://github.com.evil.io/acme/app",
            "https://github.com/acme/app;rm",
            "https://github.com/acme/..",
            "github.com/acme/app",
            "ftp://github.com/acme/app",
        ):
            with self.subTest(url=url):
                self.assertIsNone(repo_from_url(url))


class TestLinkedRepos(unittest.TestCase):
    def test_linked_repos_dedup_case_insensitive(self) -> None:
        self.assertEqual(
            linked_repos(
                [
                    "https://github.com/acme/app",
                    "https://docs.google.com/x",
                    "https://github.com/Acme/App/issues",
                ]
            ),
            ["acme/app"],
        )

    def test_linked_repos_two_repos(self) -> None:
        self.assertEqual(
            linked_repos(
                [
                    "https://github.com/acme/app",
                    "https://github.com/acme/api",
                    "https://github.com/Acme/App/pull/3",
                ]
            ),
            ["acme/app", "acme/api"],
        )


class TestPinnedRepos(unittest.TestCase):
    def test_pinned_repos_only_factory_tree(self) -> None:
        self.assertEqual(
            pinned_repos(
                [
                    "https://github.com/acme/app/tree/factory/ENG-12",
                    "https://github.com/acme/app/pull/7",
                    "https://github.com/acme/api/tree/main",
                ]
            ),
            ["acme/app"],
        )

    def test_pin_url(self) -> None:
        self.assertEqual(
            pin_url("acme/app", "ENG-12"),
            "https://github.com/acme/app/tree/factory/ENG-12",
        )
        self.assertEqual(pinned_repos([pin_url("acme/app", "ENG-12")]), ["acme/app"])


class TestParseFactoryConfig(unittest.TestCase):
    def test_parse_factory_config(self) -> None:
        self.assertEqual(
            parse_factory_config('test_command = "  python -m pytest -q "\n'),
            "python -m pytest -q",
        )
        self.assertEqual(
            parse_factory_config("test_command = 'npm test -- --grep \"a b\"'"),
            'npm test -- --grep "a b"',
        )

    def test_parse_factory_config_errors(self) -> None:
        for text in ("", "test_command = ''", "test_command = 3", "test_command = [", "outro = 'x'"):
            with self.subTest(text=text), self.assertRaises(FactoryConfigError) as ctx:
                parse_factory_config(text)
            self.assertIn(".factory.toml", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
