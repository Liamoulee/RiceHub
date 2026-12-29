"""Tests du catalogue : validation des sources et lecture du README RiceHub."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ricehub.catalog import CatalogError, CatalogService, parse_readme, parse_source
from ricehub import config

SAMPLE_README = """\
# Mon catalogue

Texte d'introduction ignoré.

<!-- RICES:START -->

## Hyprland

### Alice
<p><b>Mon bureau sombre</b> · <a href="https://github.com/alice/dotfiles">View repo</a></p>
<p>Un thème sombre et doux pour Hyprland.</p>
<p><a href="https://exemple.test/rice/alice"><img src="https://exemple.test/img/a.png" width="100%" alt="Alice"></a></p>

### Bob
<p><b>Forêt</b> · <a href="https://codeberg.org/bob/foret">View repo</a></p>
<p><i>Une description de secours en italique.</i></p>
<p><a href="https://exemple.test/rice/bob"><img src="https://exemple.test/img/b.webp" alt="Bob"></a></p>

## bspwm

### Alice
<p><b>Mon bureau sombre</b> · <a href="https://github.com/alice/dotfiles">View repo</a></p>
<p>Même autrice, même dépôt, autre WM.</p>
<p><a href="https://exemple.test/rice/alice-bspwm"><img src="https://exemple.test/img/c.png" alt="Alice"></a></p>

<!-- RICES:END -->

## Licence

Rien à voir.
"""


class ParseSourceTests(unittest.TestCase):
    def test_accepts_slug_and_urls(self) -> None:
        for value in (
            "zhaleff/RiceHub",
            "zhaleff/RiceHub/",
            "https://github.com/zhaleff/RiceHub",
            "https://github.com/zhaleff/RiceHub/tree/main",
            "https://www.github.com/zhaleff/RiceHub.git",
        ):
            with self.subTest(value=value):
                parsed = parse_source(value)
                self.assertEqual(parsed["full_name"], "zhaleff/RiceHub")
                self.assertEqual(parsed["owner"], "zhaleff")
                self.assertEqual(parsed["repo"], "RiceHub")
                self.assertEqual(parsed["url"], "https://github.com/zhaleff/RiceHub")

    def test_rejects_invalid_sources(self) -> None:
        for value in ("", "   ", "pas un depot", "https://gitlab.com/a/b", "https://github.com/owner",
                      "owner/../x", "a/b/c"):
            with self.subTest(value=value):
                with self.assertRaises(CatalogError):
                    parse_source(value)


class ParseReadmeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rices = parse_readme(SAMPLE_README)

    def test_only_marked_block_is_parsed(self) -> None:
        self.assertEqual(len(self.rices), 3)
        self.assertEqual({r["wm"] for r in self.rices}, {"Hyprland", "bspwm"})
        self.assertNotIn("Licence", {r["wm"] for r in self.rices})

    def test_rice_fields(self) -> None:
        alice = next(r for r in self.rices if r["wm"] == "Hyprland" and r["author"] == "Alice")
        self.assertEqual(alice["title"], "Mon bureau sombre")
        self.assertEqual(alice["displayTitle"], "[Hyprland] Mon bureau sombre")
        self.assertEqual(alice["repoUrl"], "https://github.com/alice/dotfiles")
        self.assertEqual(alice["repoFullName"], "alice/dotfiles")
        self.assertEqual(alice["imageUrl"], "https://exemple.test/img/a.png")
        self.assertEqual(alice["pageUrl"], "https://exemple.test/rice/alice")
        self.assertEqual(alice["description"], "Un thème sombre et doux pour Hyprland.")
        self.assertFalse(alice["fallbackDescription"])
        self.assertEqual(alice["label"], "Alice")

    def test_non_github_repo_has_no_full_name(self) -> None:
        bob = next(r for r in self.rices if r["author"] == "Bob")
        self.assertEqual(bob["repoUrl"], "https://codeberg.org/bob/foret")
        self.assertIsNone(bob["repoFullName"])

    def test_all_ids_are_unique(self) -> None:
        ids = [r["id"] for r in self.rices]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i and i.replace("-", "").replace("_", "").isalnum() for i in ids))

    def test_without_markers_still_parses(self) -> None:
        plain = "## Niri\n\n### Chloé\n<p><b>Doux</b> · <a href=\"https://github.com/c/niri\">View repo</a></p>\n<p><a href=\"https://x.test\"><img src=\"https://x.test/i.png\"></a></p>\n"
        rices = parse_readme(plain)
        self.assertEqual(len(rices), 1)
        self.assertEqual(rices[0]["author"], "Chloé")
        self.assertEqual(rices[0]["displayTitle"], "[Niri] Doux")

    def test_title_already_prefixed_is_not_doubled(self) -> None:
        readme = "## Sway\n\n### Moi\n<p><b>[Sway] Déjà préfixé</b> · <a href=\"https://github.com/m/d\">View repo</a></p>\n<p><a href=\"https://x.test\"><img src=\"https://x.test/i.png\"></a></p>\n"
        rices = parse_readme(readme)
        self.assertEqual(rices[0]["displayTitle"], "[Sway] Déjà préfixé")

    def test_empty_or_unrecognized_readme_raises(self) -> None:
        for content in ("", "   ", "# Rien\n\nAucun rice ici.\n"):
            with self.subTest(content=content[:12]):
                with self.assertRaises(CatalogError):
                    parse_readme(content)


class CatalogServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            os.environ,
            {
                "RICEHUB_DATA_DIR": str(root / "data"),
                "RICEHUB_CONFIG_DIR": str(root / "config"),
                "RICEHUB_CACHE_DIR": str(root / "cache"),
                "RICEHUB_TARGET_HOME": str(root / "home"),
            },
        )
        self.env.start()
        config.ensure_dirs()
        self.cache_path = root / "cache" / "catalog_cache.json"
        self.meta_path = root / "cache" / "repo_meta.json"
        self.service = CatalogService(cache_path=self.cache_path, meta_path=self.meta_path)

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def _seed_cache(self) -> None:
        now = config.now_iso()
        data = {
            "version": 1,
            "sources": {
                "zhaleff/RiceHub": {
                    "source": "zhaleff/RiceHub",
                    "readme": SAMPLE_README,
                    "etag": None,
                    "etag_kind": "api",
                    "fetchedAt": now,
                    "checkedAt": now,
                    "rices": parse_readme(SAMPLE_README),
                }
            },
        }
        config.atomic_write_json(self.cache_path, data)

    def test_cached_returns_none_without_cache(self) -> None:
        self.assertIsNone(self.service.cached("zhaleff/RiceHub"))

    def test_cached_decorates_without_network(self) -> None:
        self._seed_cache()
        result = self.service.cached("zhaleff/RiceHub")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertTrue(result["fromCache"])
        self.assertFalse(result["offline"])
        self.assertEqual(len(result["rices"]), 3)
        self.assertEqual(result["source"]["count"], 3)
        self.assertEqual(result["source"]["wmCount"], 2)  # « Other » n'est pas compté
        self.assertTrue(all(r["stars"] is None for r in result["rices"]))

    def test_refresh_falls_back_to_cache_when_offline(self) -> None:
        self._seed_cache()

        def boom(*_args, **_kwargs):
            raise CatalogError("Impossible de joindre GitHub. Vérifie ta connexion Internet puis réessaie.")

        with mock.patch.object(self.service, "_fetch_readme", side_effect=boom):
            result = self.service.refresh("zhaleff/RiceHub")
        self.assertTrue(result["offline"])
        self.assertTrue(result["fromCache"])
        self.assertEqual(len(result["rices"]), 3)
        self.assertIn("Impossible de joindre GitHub", result["error"] or "")

    def test_refresh_without_cache_and_offline_raises(self) -> None:
        def boom(*_args, **_kwargs):
            raise CatalogError("Impossible de joindre GitHub.")

        with mock.patch.object(self.service, "_fetch_readme", side_effect=boom):
            with self.assertRaises(CatalogError):
                self.service.refresh("zhaleff/RiceHub")

    def test_refresh_stores_readme_and_decorates_meta(self) -> None:
        readme = SAMPLE_README

        def fake_fetch(_client, _src, _entry, _force):
            return readme, 'W/"abc"', "api", True, []

        meta = {
            "version": 1,
            "repos": {
                "alice/dotfiles": {
                    "etag": None,
                    "stars": 42,
                    "pushedAt": "2026-01-02T03:04:05Z",
                    "description": "Dotfiles d'Alice",
                    "htmlUrl": "https://github.com/alice/dotfiles",
                    "archived": False,
                    "fetchedAt": config.now_iso(),
                    "checkedAt": config.now_iso(),
                    "missing": False,
                }
            },
        }
        config.atomic_write_json(self.meta_path, meta)
        with mock.patch.object(self.service, "_fetch_readme", side_effect=fake_fetch), \
                mock.patch.object(self.service, "_enrich_meta", return_value=[]):
            result = self.service.refresh("zhaleff/RiceHub")
        self.assertFalse(result["offline"])
        self.assertFalse(result["fromCache"])
        self.assertTrue(result["notModified"] is False)
        alice = [r for r in result["rices"] if r["repoFullName"] == "alice/dotfiles"]
        self.assertEqual(len(alice), 2)
        self.assertTrue(all(r["stars"] == 42 for r in alice))
        self.assertTrue(all(r["pushedAt"] == "2026-01-02T03:04:05Z" for r in alice))
        # Le README a bien été mis en cache pour un usage hors ligne.
        cached = self.service.cached("zhaleff/RiceHub")
        assert cached is not None
        self.assertEqual(len(cached["rices"]), 3)
        self.assertTrue(self.cache_path.is_file())


if __name__ == "__main__":
    unittest.main()
