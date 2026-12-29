"""Tests des utilitaires GitHub (analyse d'URL, cible de clonage)."""

from __future__ import annotations

import unittest

from ricehub.github import clone_target, parse_github_url


class ParseGithubUrlTests(unittest.TestCase):
    def test_simple_repo_urls(self) -> None:
        for url in (
            "https://github.com/owner/repo",
            "https://github.com/owner/repo/",
            "https://github.com/owner/repo.git",
            "https://www.github.com/owner/repo?tab=readme",
        ):
            with self.subTest(url=url):
                parsed = parse_github_url(url)
                assert parsed is not None
                self.assertEqual(parsed["owner"], "owner")
                self.assertEqual(parsed["repo"], "repo")
                self.assertEqual(parsed["full_name"], "owner/repo")
                self.assertIsNone(parsed["ref"])
                self.assertIsNone(parsed["subdir"])

    def test_tree_url_with_branch_and_subfolder(self) -> None:
        parsed = parse_github_url("https://github.com/owner/repo/tree/main/dotfiles/hypr")
        assert parsed is not None
        self.assertEqual(parsed["ref"], "main")
        self.assertEqual(parsed["subdir"], "dotfiles/hypr")
        self.assertEqual(parsed["canonical"], "https://github.com/owner/repo")

    def test_non_github_or_invalid_urls(self) -> None:
        for url in (
            None, 42, "", "https://codeberg.org/a/b", "https://gitlab.com/a/b",
            "https://catppuccin.com/", "https://i.ibb.co/abc/x.png",
            "https://github.com/onlyowner", "git@github.com:owner/repo.git", "javascript:alert(1)",
        ):
            with self.subTest(url=url):
                self.assertIsNone(parse_github_url(url))


class CloneTargetTests(unittest.TestCase):
    def test_github_tree_url(self) -> None:
        target = clone_target("https://github.com/owner/repo/tree/dev/sub/dir")
        assert target is not None
        self.assertEqual(target["git_url"], "https://github.com/owner/repo.git")
        self.assertEqual(target["ref"], "dev")
        self.assertEqual(target["subdir"], "sub/dir")

    def test_other_forges_use_default_branch(self) -> None:
        target = clone_target("https://codeberg.org/doccnova/serene-hyprland")
        assert target is not None
        self.assertEqual(target["git_url"], "https://codeberg.org/doccnova/serene-hyprland.git")
        self.assertIsNone(target["ref"])

        nested = clone_target("https://codeberg.org/doccnova/serene-hyprland/src/branch/main/dots")
        assert nested is not None
        self.assertEqual(nested["git_url"], "https://codeberg.org/doccnova/serene-hyprland.git")
        self.assertIsNone(nested["ref"], "les URL Codeberg/GitLab ne doivent pas inventer de branche")

        gitlab = clone_target("https://gitlab.com/a/b/-/tree/main/x")
        assert gitlab is not None
        self.assertEqual(gitlab["git_url"], "https://gitlab.com/a/b.git")
        self.assertIsNone(gitlab["ref"])

    def test_non_repo_urls(self) -> None:
        for url in (None, "", "https://catppuccin.com/", "https://i.ibb.co/x/y.png", 12):
            with self.subTest(url=url):
                self.assertIsNone(clone_target(url))


if __name__ == "__main__":
    unittest.main()
