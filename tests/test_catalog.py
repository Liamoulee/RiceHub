"""Tests du catalogue : validation des sources, rices.json, README et cache."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ricehub import config
from ricehub.github import JsonResponse, NetworkError, TextResponse
from ricehub.catalog import (
    DATA_FILE,
    FOLDER_FILE,
    FORMAT_FOLDERS,
    FORMAT_JSON,
    FORMAT_README,
    README_FILE,
    RICE_FILE,
    CatalogError,
    CatalogService,
    _FileNotFound,
    make_rice_id,
    parse_folders_data,
    parse_readme,
    parse_rices_data,
    parse_source,
)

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

SAMPLE_JSON = json.dumps(
    {
        "version": 1,
        "updatedAt": "2026-12-29T12:00:00Z",
        "rices": [
            {
                "id": "alice-hypr",
                "wm": "Hyprland",
                "author": "Alice",
                "title": "Mon bureau sombre",
                "description": "Un thème sombre et doux pour Hyprland.",
                "repoUrl": "https://github.com/alice/dotfiles",
                "imageUrl": "https://exemple.test/img/a.png",
                "pageUrl": "https://exemple.test/rice/alice",
            },
            {
                "wm": "Niri",
                "creator": "Chloé",
                "name": "Doux",
                "desc": "Description Niri.",
                "repo": "https://codeberg.org/chloe/niri",
                "screenshot": "https://exemple.test/img/n.webp",
            },
        ],
    },
    ensure_ascii=False,
)


SAMPLE_LIGHT_JSON = json.dumps(
    {
        "version": 1,
        "rices": [
            {
                "id": "hyprland-monoland-a6264913",
                "wm": "Hyprland",
                "author": "AdiKsOn",
                "title": "MonoLand",
                "description": "Un thème monochrome.",
                "imageUrl": "https://raw.githubusercontent.com/Liamoulee/RiceHub-Data/HEAD/hyprland/monoland/screenshot.webp",
                "configUrl": "https://github.com/Liamoulee/RiceHub-Data/tree/HEAD/hyprland/monoland/configs",
            },
            {
                "id": "kde-i-love-catppuccin-00000000",
                "wm": "KDE",
                "author": "Jotalea",
                "title": "I love catppuccin",
                "description": "Un thème KDE.",
                "imageUrl": "https://raw.githubusercontent.com/Liamoulee/RiceHub-Data/HEAD/kde/i-love-catppuccin/screenshot.png",
            },
        ],
    },
    ensure_ascii=False,
)


class ParseSourceTests(unittest.TestCase):
    def test_accepts_slug_and_urls(self) -> None:
        for value in (
            "Liamoulee/RiceHub-Data",
            "Liamoulee/RiceHub-Data/",
            "https://github.com/Liamoulee/RiceHub-Data",
            "https://github.com/Liamoulee/RiceHub-Data/tree/main",
            "https://www.github.com/Liamoulee/RiceHub-Data.git",
        ):
            with self.subTest(value=value):
                parsed = parse_source(value)
                self.assertEqual(parsed["full_name"], "Liamoulee/RiceHub-Data")
                self.assertEqual(parsed["owner"], "Liamoulee")
                self.assertEqual(parsed["repo"], "RiceHub-Data")
                self.assertEqual(parsed["url"], "https://github.com/Liamoulee/RiceHub-Data")

    def test_default_source_is_ricehub_data(self) -> None:
        self.assertEqual(config.DEFAULT_SOURCE, "Liamoulee/RiceHub-Data")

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


class ParseRicesDataTests(unittest.TestCase):
    def test_parses_object_with_rates_and_aliases(self) -> None:
        rices = parse_rices_data(SAMPLE_JSON)
        self.assertEqual(len(rices), 2)
        alice = rices[0]
        self.assertEqual(alice["id"], "alice-hypr")
        self.assertEqual(alice["wm"], "Hyprland")
        self.assertEqual(alice["author"], "Alice")
        self.assertEqual(alice["label"], "Alice")
        self.assertEqual(alice["title"], "Mon bureau sombre")
        self.assertEqual(alice["displayTitle"], "[Hyprland] Mon bureau sombre")
        self.assertEqual(alice["description"], "Un thème sombre et doux pour Hyprland.")
        self.assertFalse(alice["fallbackDescription"])
        self.assertEqual(alice["repoUrl"], "https://github.com/alice/dotfiles")
        self.assertEqual(alice["repoFullName"], "alice/dotfiles")
        self.assertEqual(alice["imageUrl"], "https://exemple.test/img/a.png")
        self.assertEqual(alice["pageUrl"], "https://exemple.test/rice/alice")

        chloe = rices[1]
        self.assertEqual(chloe["author"], "Chloé")
        self.assertEqual(chloe["title"], "Doux")
        self.assertEqual(chloe["description"], "Description Niri.")
        self.assertEqual(chloe["repoUrl"], "https://codeberg.org/chloe/niri")
        self.assertIsNone(chloe["repoFullName"])
        self.assertEqual(
            chloe["id"],
            make_rice_id("Niri", "Chloé", "Doux", "https://codeberg.org/chloe/niri"),
        )

    def test_lightweight_index_without_repo_url(self) -> None:
        rices = parse_rices_data(SAMPLE_LIGHT_JSON)
        self.assertEqual(len(rices), 2)
        first = rices[0]
        self.assertEqual(first["title"], "MonoLand")
        self.assertIn("monochrome", first["description"])
        self.assertEqual(
            first["imageUrl"],
            "https://raw.githubusercontent.com/Liamoulee/RiceHub-Data/HEAD/hyprland/monoland/screenshot.webp",
        )
        self.assertEqual(
            first["configUrl"],
            "https://github.com/Liamoulee/RiceHub-Data/tree/HEAD/hyprland/monoland/configs",
        )
        self.assertIsNone(first["repoUrl"])
        self.assertIsNone(first["repoFullName"])
        self.assertIsNone(rices[1]["configUrl"])

    def test_accepts_bare_list_and_defaults(self) -> None:
        raw = json.dumps([
            {
                "title": "Sans auteur",
                "repoUrl": "https://github.com/owner/repo",
                "imageUrl": "https://exemple.test/i.png",
                "fallbackDescription": True,
            },
            {
                "wm": "Sway",
                "author": "Moi",
                "title": "Sans image",
                "repoUrl": "https://github.com/me/dots",
            },
            {"wm": "Sway", "author": "Moi", "title": "Incomplète"},
            "pas un objet",
        ])
        rices = parse_rices_data(raw)
        self.assertEqual(len(rices), 2)
        first = rices[0]
        self.assertEqual(first["wm"], "Other")
        self.assertEqual(first["author"], "owner")
        self.assertEqual(first["displayTitle"], "[Other] Sans auteur")
        self.assertTrue(first["fallbackDescription"])
        self.assertEqual(first["imageUrl"], "https://exemple.test/i.png")
        second = rices[1]
        self.assertEqual(second["title"], "Sans image")
        self.assertIsNone(second["imageUrl"])

    def test_invalid_id_generated_and_duplicates_salted(self) -> None:
        raw = json.dumps([
            {"id": "../evil", "wm": "Sway", "author": "A", "title": "Un", "repoUrl": "https://github.com/a/one"},
            {"id": "same", "wm": "Sway", "author": "A", "title": "Deux", "repoUrl": "https://github.com/a/two"},
            {"id": "same", "wm": "Sway", "author": "A", "title": "Trois", "repoUrl": "https://github.com/a/three"},
        ])
        rices = parse_rices_data(raw)
        self.assertEqual(len(rices), 3)
        self.assertEqual(rices[0]["id"], make_rice_id("Sway", "A", "Un", "https://github.com/a/one"))
        self.assertNotIn("..", rices[0]["id"])
        self.assertEqual(rices[1]["id"], "same")
        self.assertNotEqual(rices[2]["id"], "same")
        self.assertTrue(rices[2]["id"].startswith("same-"))

    def test_unsafe_urls_are_rejected(self) -> None:
        raw = json.dumps([
            {"wm": "Sway", "author": "A", "title": "X", "repoUrl": "http://github.com/a/b", "imageUrl": "https://x.test/i.png"},
            {"wm": "Sway", "author": "A", "title": "Y", "repoUrl": "https://github.com/a/b", "imageUrl": "javascript:alert(1)"},
        ])
        rices = parse_rices_data(raw)
        self.assertEqual(len(rices), 2)
        self.assertIsNone(rices[0]["repoUrl"])
        self.assertEqual(rices[0]["imageUrl"], "https://x.test/i.png")
        self.assertEqual(rices[1]["repoUrl"], "https://github.com/a/b")
        self.assertIsNone(rices[1]["imageUrl"])

    def test_invalid_documents_raise(self) -> None:
        cases = [
            "",
            "   ",
            "{bad json",
            "[]",
            json.dumps({"version": 1}),
            json.dumps({"rices": [{"wm": "Sway", "author": "A"}]}),
            json.dumps({"rices": "nope"}),
        ]
        for content in cases:
            with self.subTest(content=content[:20]):
                with self.assertRaises(CatalogError):
                    parse_rices_data(content)


SAMPLE_FOLDER_BUNDLE = json.dumps(
    {
        "tree": "tree-sha",
        "files": {
            "hyprland/monoland/rice.json": json.dumps(
                {
                    "id": "hyprland-monoland-a6264913",
                    "wm": "Hyprland",
                    "author": "AdiKsOn",
                    "title": "MonoLand",
                    "description": "Un thème monochrome.",
                    "repoUrl": "https://github.com/AdiKsOnDev/Monoland",
                    "image": "screenshot.webp",
                    "pageUrl": "https://ricehubx.vercel.app/rice/monoland",
                    "configs": "configs",
                },
                ensure_ascii=False,
            ),
            "kde/i-love-catppuccin/rice.json": json.dumps(
                {
                    "wm": "KDE",
                    "author": "Jotalea",
                    "title": "I love catppuccin",
                    "repoUrl": "https://catppuccin.com/",
                    "image": "screenshot.png",
                },
                ensure_ascii=False,
            ),
            "hyprland/ignored.txt": "pas un rice",
        },
    },
    ensure_ascii=False,
)


class ParseFoldersTests(unittest.TestCase):
    def test_parses_folder_entries_and_resolves_relative_assets(self) -> None:
        src = parse_source("Liamoulee/RiceHub-Data")
        rices = parse_folders_data(SAMPLE_FOLDER_BUNDLE, src)
        self.assertEqual(len(rices), 2)
        monoland = rices[0]
        self.assertEqual(monoland["id"], "hyprland-monoland-a6264913")
        self.assertEqual(monoland["wm"], "Hyprland")
        self.assertEqual(monoland["displayTitle"], "[Hyprland] MonoLand")
        self.assertEqual(
            monoland["imageUrl"],
            "https://raw.githubusercontent.com/Liamoulee/RiceHub-Data/HEAD/hyprland/monoland/screenshot.webp",
        )
        self.assertEqual(
            monoland["configUrl"],
            "https://github.com/Liamoulee/RiceHub-Data/tree/HEAD/hyprland/monoland/configs",
        )
        self.assertEqual(monoland["repoUrl"], "https://github.com/AdiKsOnDev/Monoland")
        self.assertEqual(monoland["repoFullName"], "AdiKsOnDev/Monoland")

        kde = rices[1]
        self.assertEqual(kde["wm"], "KDE")
        self.assertEqual(
            kde["imageUrl"],
            "https://raw.githubusercontent.com/Liamoulee/RiceHub-Data/HEAD/kde/i-love-catppuccin/screenshot.png",
        )
        self.assertIsNone(kde["configUrl"])
        self.assertIsNone(kde["repoFullName"])

    def test_rejects_unsafe_relative_paths_and_invalid_documents(self) -> None:
        src = parse_source("Liamoulee/RiceHub-Data")
        raw = json.dumps(
            {
                "tree": "x",
                "files": {
                    "hyprland/evil/rice.json": json.dumps(
                        {
                            "wm": "Hyprland",
                            "author": "A",
                            "title": "Evil",
                            "repoUrl": "https://github.com/a/b",
                            "image": "../../secret.png",
                            "configs": "../elsewhere",
                        }
                    )
                },
            }
        )
        rices = parse_folders_data(raw, src)
        self.assertEqual(len(rices), 1)
        self.assertIsNone(rices[0]["imageUrl"])
        self.assertIsNone(rices[0]["configUrl"])
        for bad in ("", "   ", "{bad", "{}", json.dumps({"files": {}})):
            with self.subTest(bad=bad[:10]):
                with self.assertRaises(CatalogError):
                    parse_folders_data(bad, src)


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
        """Ancien cache (format README, sans champ format/file)."""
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

    def _seed_json_cache(self) -> None:
        now = config.now_iso()
        data = {
            "version": 1,
            "sources": {
                "Liamoulee/RiceHub-Data": {
                    "source": "Liamoulee/RiceHub-Data",
                    "raw": SAMPLE_JSON,
                    "format": FORMAT_JSON,
                    "file": DATA_FILE,
                    "etag": 'W/"json"',
                    "etag_kind": "api",
                    "fetchedAt": now,
                    "checkedAt": now,
                    "rices": parse_rices_data(SAMPLE_JSON),
                }
            },
        }
        config.atomic_write_json(self.cache_path, data)

    def test_cached_returns_none_without_cache(self) -> None:
        self.assertIsNone(self.service.cached("Liamoulee/RiceHub-Data"))

    def test_cached_reads_legacy_readme_cache(self) -> None:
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

    def test_cached_reads_json_cache(self) -> None:
        self._seed_json_cache()
        result = self.service.cached("Liamoulee/RiceHub-Data")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(len(result["rices"]), 2)
        self.assertEqual(result["rices"][0]["id"], "alice-hypr")
        self.assertEqual(result["rices"][1]["author"], "Chloé")
        self.assertEqual(result["rices"][0]["repoFullName"], "alice/dotfiles")

    def test_refresh_falls_back_to_cache_when_offline(self) -> None:
        self._seed_json_cache()

        def boom(*_args, **_kwargs):
            raise CatalogError("Impossible de joindre GitHub. Vérifie ta connexion Internet puis réessaie.")

        with mock.patch.object(self.service, "_fetch_document", side_effect=boom):
            result = self.service.refresh("Liamoulee/RiceHub-Data")
        self.assertTrue(result["offline"])
        self.assertTrue(result["fromCache"])
        self.assertEqual(len(result["rices"]), 2)
        self.assertIn("Impossible de joindre GitHub", result["error"] or "")

    def test_refresh_without_cache_and_offline_raises(self) -> None:
        def boom(*_args, **_kwargs):
            raise CatalogError("Impossible de joindre GitHub.")

        with mock.patch.object(self.service, "_fetch_document", side_effect=boom):
            with self.assertRaises(CatalogError):
                self.service.refresh("Liamoulee/RiceHub-Data")

    def test_refresh_stores_json_catalogue_and_decorates_meta(self) -> None:
        def fake_fetch(_client, _src, _entry, _force):
            return SAMPLE_JSON, 'W/"abc"', "api", True, [], FORMAT_JSON, DATA_FILE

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
        with mock.patch.object(self.service, "_fetch_document", side_effect=fake_fetch), \
                mock.patch.object(self.service, "_enrich_meta", return_value=[]):
            result = self.service.refresh("Liamoulee/RiceHub-Data")
        self.assertFalse(result["offline"])
        self.assertFalse(result["fromCache"])
        self.assertFalse(result["notModified"])
        self.assertTrue(result["changed"])
        self.assertEqual(len(result["rices"]), 2)
        alice = result["rices"][0]
        self.assertEqual(alice["stars"], 42)
        self.assertEqual(alice["pushedAt"], "2026-01-02T03:04:05Z")
        # Le JSON a bien été mis en cache pour un usage hors ligne.
        cached = self.service.cached("Liamoulee/RiceHub-Data")
        assert cached is not None
        self.assertEqual(len(cached["rices"]), 2)
        cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
        entry = cache["sources"]["Liamoulee/RiceHub-Data"]
        self.assertEqual(entry["format"], FORMAT_JSON)
        self.assertEqual(entry["file"], DATA_FILE)
        self.assertEqual(entry["raw"], SAMPLE_JSON)

    def test_refresh_reads_legacy_readme_source(self) -> None:
        def fake_fetch(_client, _src, _entry, _force):
            return SAMPLE_README, 'W/"readme"', "api", True, [], FORMAT_README, README_FILE

        with mock.patch.object(self.service, "_fetch_document", side_effect=fake_fetch), \
                mock.patch.object(self.service, "_enrich_meta", return_value=[]):
            result = self.service.refresh("zhaleff/RiceHub")
        self.assertEqual(len(result["rices"]), 3)
        self.assertEqual(result["rices"][0]["displayTitle"], "[Hyprland] Mon bureau sombre")
        cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
        entry = cache["sources"]["zhaleff/RiceHub"]
        self.assertEqual(entry["format"], FORMAT_README)
        self.assertEqual(entry["file"], README_FILE)

    def test_refresh_not_modified_uses_cache(self) -> None:
        self._seed_json_cache()

        def fake_fetch(_client, _src, _entry, _force):
            return SAMPLE_JSON, 'W/"json"', "api", False, [], FORMAT_JSON, DATA_FILE

        with mock.patch.object(self.service, "_fetch_document", side_effect=fake_fetch), \
                mock.patch.object(self.service, "_enrich_meta", return_value=[]):
            result = self.service.refresh("Liamoulee/RiceHub-Data")
        self.assertTrue(result["notModified"])
        self.assertFalse(result["changed"])
        self.assertEqual(len(result["rices"]), 2)
        cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
        self.assertEqual(cache["sources"]["Liamoulee/RiceHub-Data"]["etag"], 'W/"json"')

    def test_fetch_document_falls_back_to_readme(self) -> None:
        entry = None
        seen: list[str] = []

        def fake_file(_client, _src, filename, _entry, _force):
            seen.append(filename)
            if filename == DATA_FILE:
                raise _FileNotFound(filename)
            return SAMPLE_README, 'W/"r"', "raw", True, []

        with mock.patch.object(self.service, "_fetch_file", side_effect=fake_file), \
                mock.patch.object(self.service, "_fetch_folders", side_effect=_FileNotFound(FOLDER_FILE)):
            raw, etag, kind, fetched_new, warnings, fmt, filename = self.service._fetch_document(
                mock.Mock(), parse_source("zhaleff/RiceHub"), entry, False
            )
        self.assertEqual(seen, [DATA_FILE, README_FILE])
        self.assertEqual(raw, SAMPLE_README)
        self.assertEqual((etag, kind, fetched_new, warnings), ('W/"r"', "raw", True, []))
        self.assertEqual((fmt, filename), (FORMAT_README, README_FILE))

    def test_fetch_document_prefers_folders_over_readme(self) -> None:
        seen: list[str] = []

        def fake_file(_client, _src, filename, _entry, _force):
            seen.append(filename)
            raise _FileNotFound(filename)

        def fake_folders(_client, _src, _entry, _force):
            return SAMPLE_FOLDER_BUNDLE, 'W/"tree"', "api", True, [], FORMAT_FOLDERS, FOLDER_FILE

        with mock.patch.object(self.service, "_fetch_file", side_effect=fake_file), \
                mock.patch.object(self.service, "_fetch_folders", side_effect=fake_folders):
            raw, etag, kind, fetched_new, warnings, fmt, filename = self.service._fetch_document(
                mock.Mock(), parse_source("Liamoulee/RiceHub-Data"), None, False
            )
        self.assertEqual(seen, [DATA_FILE])
        self.assertEqual(raw, SAMPLE_FOLDER_BUNDLE)
        self.assertEqual((etag, kind, fetched_new, warnings), ('W/"tree"', "api", True, []))
        self.assertEqual((fmt, filename), (FORMAT_FOLDERS, FOLDER_FILE))

    def test_refresh_stores_folder_catalogue(self) -> None:
        def fake_fetch(_client, _src, _entry, _force):
            return SAMPLE_FOLDER_BUNDLE, 'W/"tree"', "api", True, [], FORMAT_FOLDERS, FOLDER_FILE

        with mock.patch.object(self.service, "_fetch_document", side_effect=fake_fetch), \
                mock.patch.object(self.service, "_enrich_meta", return_value=[]):
            result = self.service.refresh("Liamoulee/RiceHub-Data")
        self.assertEqual(len(result["rices"]), 2)
        self.assertEqual(result["rices"][0]["configUrl"], "https://github.com/Liamoulee/RiceHub-Data/tree/HEAD/hyprland/monoland/configs")
        cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
        entry = cache["sources"]["Liamoulee/RiceHub-Data"]
        self.assertEqual(entry["format"], FORMAT_FOLDERS)
        self.assertEqual(entry["file"], FOLDER_FILE)
        self.assertEqual(entry["raw"], SAMPLE_FOLDER_BUNDLE)
        cached = self.service.cached("Liamoulee/RiceHub-Data")
        assert cached is not None
        self.assertEqual(len(cached["rices"]), 2)

    def test_fetch_document_always_prefers_json_index(self) -> None:
        seen: list[str] = []

        def fake_file(_client, _src, filename, _entry, _force):
            seen.append(filename)
            if filename == DATA_FILE:
                return SAMPLE_LIGHT_JSON, 'W/"idx"', "api", True, []
            raise _FileNotFound(filename)

        def fake_folders(_client, _src, _entry, _force):
            raise AssertionError("les dossiers ne doivent pas être lus quand rices.json existe")

        entry = {
            "format": FORMAT_FOLDERS,
            "file": FOLDER_FILE,
            "raw": SAMPLE_FOLDER_BUNDLE,
            "etag": 'W/"tree"',
            "etag_kind": "api",
        }
        with mock.patch.object(self.service, "_fetch_file", side_effect=fake_file), \
                mock.patch.object(self.service, "_fetch_folders", side_effect=fake_folders):
            raw, etag, kind, fetched_new, warnings, fmt, filename = self.service._fetch_document(
                mock.Mock(), parse_source("Liamoulee/RiceHub-Data"), entry, False
            )
        self.assertEqual(seen, [DATA_FILE])
        self.assertEqual(raw, SAMPLE_LIGHT_JSON)
        self.assertEqual((etag, kind, fetched_new, warnings, fmt, filename),
                         ('W/"idx"', "api", True, [], FORMAT_JSON, DATA_FILE))

    def test_refresh_lightweight_index_skips_repo_metadata_calls(self) -> None:
        def fake_fetch(_client, _src, _entry, _force):
            return SAMPLE_LIGHT_JSON, 'W/"idx"', "api", True, [], FORMAT_JSON, DATA_FILE

        with mock.patch.object(self.service, "_fetch_document", side_effect=fake_fetch), \
                mock.patch.object(self.service, "_enrich_meta", side_effect=AssertionError("appel méta inattendu")), \
                mock.patch.object(self.service, "_fetch_folders", side_effect=AssertionError("appel dossiers inattendu")):
            result = self.service.refresh("Liamoulee/RiceHub-Data")
        self.assertEqual(len(result["rices"]), 2)
        first = result["rices"][0]
        self.assertEqual(first["title"], "MonoLand")
        self.assertEqual(first["imageUrl"], "https://raw.githubusercontent.com/Liamoulee/RiceHub-Data/HEAD/hyprland/monoland/screenshot.webp")
        self.assertEqual(first["configUrl"], "https://github.com/Liamoulee/RiceHub-Data/tree/HEAD/hyprland/monoland/configs")
        self.assertIsNone(first["repoUrl"])
        self.assertIsNone(first["stars"])
        self.assertEqual(result["warnings"], [])
        cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
        entry = cache["sources"]["Liamoulee/RiceHub-Data"]
        self.assertEqual(entry["format"], FORMAT_JSON)
        self.assertEqual(entry["file"], DATA_FILE)
        self.assertEqual(entry["raw"], SAMPLE_LIGHT_JSON)
        cached = self.service.cached("Liamoulee/RiceHub-Data")
        assert cached is not None
        self.assertEqual(len(cached["rices"]), 2)

    def test_fetch_folders_lists_tree_and_reads_rice_json(self) -> None:
        src = parse_source("Liamoulee/RiceHub-Data")
        client = mock.Mock()
        client.get_json.return_value = JsonResponse(
            data={
                "sha": "tree-sha",
                "truncated": False,
                "tree": [
                    {"path": "hyprland/monoland/rice.json", "type": "blob"},
                    {"path": "hyprland/monoland/screenshot.webp", "type": "blob"},
                    {"path": "hyprland", "type": "tree"},
                ],
            },
            etag='W/"tree"',
            not_modified=False,
        )
        client.get_text.return_value = TextResponse(
            text=json.dumps(
                {
                    "id": "hyprland-monoland-a6264913",
                    "wm": "Hyprland",
                    "author": "AdiKsOn",
                    "title": "MonoLand",
                    "repoUrl": "https://github.com/AdiKsOnDev/Monoland",
                    "image": "screenshot.webp",
                    "configs": "configs",
                }
            ),
            etag=None,
            not_modified=False,
        )
        raw, etag, kind, fetched_new, warnings, fmt, filename = self.service._fetch_folders(
            client, src, None, False
        )
        self.assertEqual((etag, kind, fetched_new, warnings, fmt, filename), ('W/"tree"', "api", True, [], FORMAT_FOLDERS, FOLDER_FILE))
        called_url = client.get_json.call_args.args[0]
        self.assertIn("/repos/Liamoulee/RiceHub-Data/git/trees/HEAD?recursive=1", called_url)
        raw_url = client.get_text.call_args.args[0]
        self.assertEqual(
            raw_url,
            "https://raw.githubusercontent.com/Liamoulee/RiceHub-Data/HEAD/hyprland/monoland/rice.json",
        )
        rices = parse_folders_data(raw, src)
        self.assertEqual(len(rices), 1)
        self.assertEqual(rices[0]["configUrl"], "https://github.com/Liamoulee/RiceHub-Data/tree/HEAD/hyprland/monoland/configs")

    def test_fetch_folders_supports_not_modified(self) -> None:
        src = parse_source("Liamoulee/RiceHub-Data")
        entry = {
            "format": FORMAT_FOLDERS,
            "file": FOLDER_FILE,
            "raw": SAMPLE_FOLDER_BUNDLE,
            "etag": 'W/"tree"',
            "etag_kind": "api",
        }
        client = mock.Mock()
        client.get_json.return_value = JsonResponse(data=None, etag='W/"tree"', not_modified=True)
        raw, etag, kind, fetched_new, warnings, fmt, filename = self.service._fetch_folders(
            client, src, entry, False
        )
        self.assertEqual(raw, SAMPLE_FOLDER_BUNDLE)
        self.assertEqual((fetched_new, fmt, filename), (False, FORMAT_FOLDERS, FOLDER_FILE))
        self.assertEqual(client.get_json.call_args.kwargs.get("etag"), 'W/"tree"')
        client.get_text.assert_not_called()

    def test_fetch_folders_explains_oversized_tree(self) -> None:
        src = parse_source("Liamoulee/RiceHub-Data")
        client = mock.Mock()
        client.get_json.side_effect = NetworkError("La réponse dépasse la taille maximale autorisée.")
        with self.assertRaises(CatalogError) as ctx:
            self.service._fetch_folders(client, src, None, True)
        self.assertIn("trop volumineux", str(ctx.exception))
        self.assertIn("rices.json", str(ctx.exception))

    def test_fetch_document_reports_missing_catalogue(self) -> None:
        def fake_file(_client, _src, filename, _entry, _force):
            raise _FileNotFound(filename)

        with mock.patch.object(self.service, "_fetch_file", side_effect=fake_file), \
                mock.patch.object(self.service, "_fetch_folders", side_effect=_FileNotFound(FOLDER_FILE)):
            with self.assertRaises(CatalogError) as ctx:
                self.service._fetch_document(mock.Mock(), parse_source("a/b"), None, False)
        message = str(ctx.exception)
        self.assertIn("a/b", message)
        self.assertIn(DATA_FILE, message)
        self.assertIn(README_FILE, message)


if __name__ == "__main__":
    unittest.main()
