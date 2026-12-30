"""Tests de la couche API (sans GTK ni réseau)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ricehub
from ricehub import config
from ricehub.api import ALLOWED_METHODS, Api, ApiError


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = mock.patch.dict(
            os.environ,
            {
                "RICEHUB_DATA_DIR": str(self.root / "data"),
                "RICEHUB_CONFIG_DIR": str(self.root / "config"),
                "RICEHUB_CACHE_DIR": str(self.root / "cache"),
                "RICEHUB_TARGET_HOME": str(self.home),
            },
        )
        self.env.start()
        self.events: list[tuple[str, dict]] = []
        self.opened: list[str] = []
        self.quit_calls: list[int] = []
        self.api = Api(
            emit=lambda event, payload: self.events.append((event, payload)),
            open_uri=lambda uri: (self.opened.append(uri), True)[1],
            quit_app=lambda: self.quit_calls.append(1),
        )
        self.rice = {
            "id": "demo-rice",
            "wm": "Hyprland",
            "author": "Alice",
            "title": "Démo",
            "displayTitle": "[Hyprland] Démo",
            "repoUrl": "https://github.com/alice/dotfiles",
            "repoFullName": "alice/dotfiles",
            "imageUrl": None,
        }
        self.api._catalog = {
            "rices": [self.rice],
            "source": {"repo": "Liamoulee/RiceHub-Data", "url": "https://github.com/Liamoulee/RiceHub-Data", "count": 1, "wmCount": 1},
        }

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    # -- bootstrap / catalog ---------------------------------------------------
    def test_bootstrap_public_shape(self) -> None:
        result = self.api.handle("app.bootstrap", {})
        self.assertEqual(result["settings"]["source"], "Liamoulee/RiceHub-Data")
        self.assertEqual(result["settings"]["appVersion"], ricehub.__version__)
        self.assertEqual(result["targetHome"], str(self.home))
        self.assertEqual(len(result["catalog"]["rices"]), 1)
        self.assertIn("downloads", result["state"])
        self.assertIn("backups", result["state"])

    def test_allowed_methods_and_unknown_method(self) -> None:
        self.assertIn("rice.apply", ALLOWED_METHODS)
        with self.assertRaises(ApiError):
            self.api.handle("app.inconnue", {})
        self.assertEqual(self.api.handle("app.quit", {}), {"ok": True})
        self.assertEqual(self.quit_calls, [1])

    # -- favorites -------------------------------------------------------------
    def test_favorite_toggles_and_emits_state(self) -> None:
        result = self.api.handle("rice.favorite", {"id": "demo-rice"})
        self.assertEqual(result["state"]["favorites"], ["demo-rice"])
        self.assertEqual(self.events[-1][0], "state.updated")
        result = self.api.handle("rice.favorite", {"id": "demo-rice", "favorite": False})
        self.assertEqual(result["state"]["favorites"], [])
        with self.assertRaises(ApiError):
            self.api.handle("rice.favorite", {"id": "demo-rice", "favorite": "oui"})

    def test_favorite_rejects_invalid_ids(self) -> None:
        for bad in (None, 3, "", "../bad", "inconnu-rice-xyz"):
            with self.subTest(bad=bad):
                with self.assertRaises(ApiError):
                    self.api.handle("rice.favorite", {"id": bad})

    # -- external / folders ----------------------------------------------------
    def test_external_open_only_allows_https(self) -> None:
        self.assertEqual(self.api.handle("external.open", {"url": "https://example.org/a"}), {"opened": True})
        self.assertEqual(self.opened[-1], "https://example.org/a")
        for bad in ("http://example.org", "file:///etc/passwd", "javascript:alert(1)", "pas une url", 42):
            with self.subTest(url=bad):
                with self.assertRaises(ApiError):
                    self.api.handle("external.open", {"url": bad})

    def test_folder_open(self) -> None:
        self.assertTrue(self.api.handle("folder.open", {"target": "data"})["opened"])
        self.assertTrue(self.opened[-1].startswith("file://"))
        self.assertTrue(self.api.handle("folder.open", {"target": "backups"})["opened"])
        with self.assertRaises(ApiError):
            self.api.handle("folder.open", {"target": "download", "id": "demo-rice"})
        with self.assertRaises(ApiError):
            self.api.handle("folder.open", {"target": "inconnu"})

    def test_external_open_failure_is_reported(self) -> None:
        api = Api(open_uri=lambda uri: False)
        api._catalog = self.api._catalog
        with self.assertRaises(ApiError):
            api.handle("external.open", {"url": "https://example.org"})

    # -- settings --------------------------------------------------------------
    def test_settings_same_source_is_noop(self) -> None:
        result = self.api.handle("settings.update", {"source": "https://github.com/Liamoulee/RiceHub-Data"})
        self.assertFalse(result["changed"])
        self.assertEqual(len(result["catalog"]["rices"]), 1)
        self.assertTrue(self.api.handle("settings.update", {"source": "Liamoulee/RiceHub-Data"})["changed"] is False)

    def test_settings_token_set_and_clear(self) -> None:
        fake_catalog = {
            "rices": [self.rice],
            "source": {"repo": "Liamoulee/RiceHub-Data", "url": "https://github.com/Liamoulee/RiceHub-Data", "count": 1, "wmCount": 1},
            "offline": False,
            "warnings": [],
        }
        with mock.patch.object(self.api.catalog_service, "refresh", return_value=fake_catalog):
            result = self.api.handle("settings.update", {"source": "Liamoulee/RiceHub-Data", "token": "ghp_test"})
        self.assertTrue(result["changed"])
        self.assertTrue(result["settings"]["hasToken"])
        stored = config.load_json(config.settings_path(), None)
        self.assertEqual(stored["token"], "ghp_test")
        self.assertEqual(stored["source"], "Liamoulee/RiceHub-Data")
        mode = config.settings_path().stat().st_mode & 0o777
        self.assertEqual(oct(mode), oct(0o600))
        with mock.patch.object(self.api.catalog_service, "refresh", return_value=fake_catalog):
            result = self.api.handle("settings.update", {"source": "Liamoulee/RiceHub-Data", "clearToken": True})
        self.assertTrue(result["changed"])
        self.assertFalse(result["settings"]["hasToken"])
        stored = config.load_json(config.settings_path(), None)
        self.assertEqual(stored["token"], "")
        noop = self.api.handle("settings.update", {"source": "Liamoulee/RiceHub-Data", "token": "   "})
        self.assertFalse(noop["changed"])

    def test_settings_rejects_invalid_source(self) -> None:
        with self.assertRaises(ApiError):
            self.api.handle("settings.update", {"source": "pas un depot"})
        with self.assertRaises(ApiError):
            self.api.handle("settings.update", {})
        self.assertEqual(self.api._settings["source"], "Liamoulee/RiceHub-Data")

    def test_settings_failed_refresh_keeps_old_settings(self) -> None:
        from ricehub.catalog import CatalogError

        def fail(*_args, **_kwargs):
            raise CatalogError("Dépôt introuvable.")

        with mock.patch.object(self.api.catalog_service, "refresh", side_effect=fail):
            with self.assertRaises(ApiError):
                self.api.handle("settings.update", {"source": "autre/depot"})
        self.assertEqual(self.api._settings["source"], "Liamoulee/RiceHub-Data")
        self.assertFalse(config.settings_path().exists())

    # -- plan / apply / restore ------------------------------------------------
    def _seed_download(self) -> Path:
        repo = config.downloads_dir() / "demo-rice" / "repo"
        write(repo / ".config/kitty/kitty.conf", "font_size 12\n")
        write(repo / ".zshrc", "NEW ZSHRC\n")
        write(self.home / ".zshrc", "REAL ZSHRC\n")
        state = config.load_json(config.state_path(), {"version": 1})
        state["downloads"] = {
            "demo-rice": {
                "id": "demo-rice",
                "path": str(repo),
                "downloadedAt": config.now_iso(),
                "sizeBytes": 10,
                "repoUrl": self.rice["repoUrl"],
                "rice": {k: self.rice.get(k) for k in ("id", "wm", "title", "displayTitle", "repoUrl")},
            }
        }
        config.atomic_write_json(config.state_path(), state)
        self.api.manager.reload()
        return repo

    def test_plan_apply_restore_flow(self) -> None:
        self._seed_download()
        plan = self.api.handle("rice.plan", {"id": "demo-rice"})["plan"]
        self.assertEqual([i["targetRel"] for i in plan["items"]], [".config/kitty", ".zshrc"])
        self.assertEqual(plan["conflicts"], 1)

        applied = self.api.handle("rice.apply", {"id": "demo-rice"})
        result = applied["result"]
        self.assertEqual(result["fileCount"], 2)
        self.assertEqual(result["replacedCount"], 1)
        self.assertEqual(result["createdCount"], 1)
        self.assertEqual((self.home / ".zshrc").read_text(), "NEW ZSHRC\n")
        self.assertEqual((self.home / ".config/kitty/kitty.conf").read_text(), "font_size 12\n")
        self.assertIn("demo-rice", applied["state"]["applied"])

        restored = self.api.handle("rice.restore", {"backupId": result["backupId"]})
        self.assertEqual(restored["result"]["restoredCount"], 1)
        self.assertEqual(restored["result"]["removedCount"], 1)
        self.assertEqual((self.home / ".zshrc").read_text(), "REAL ZSHRC\n")
        self.assertFalse((self.home / ".config").exists())
        self.assertNotIn("demo-rice", restored["state"]["applied"])

        with self.assertRaises(ApiError):
            self.api.handle("rice.restore", {"backupId": result["backupId"]})
        with self.assertRaises(ApiError):
            self.api.handle("rice.restore", {"backupId": "../evil"})

    def test_remove_rice_clears_download_and_emits_state(self) -> None:
        repo = self._seed_download()
        self.api.handle("rice.apply", {"id": "demo-rice"})
        result = self.api.handle("rice.remove", {"id": "demo-rice"})
        self.assertNotIn("demo-rice", result["state"]["downloads"])
        self.assertNotIn("demo-rice", result["state"]["applied"])
        self.assertFalse(repo.exists())
        self.assertEqual(self.events[-1][0], "state.updated")
        with self.assertRaises(ApiError):
            self.api.handle("rice.remove", {"id": "demo-rice"})
        for bad in (None, 3, "../bad", ".."):
            with self.subTest(bad=bad):
                with self.assertRaises(ApiError):
                    self.api.handle("rice.remove", {"id": bad})

    def test_unknown_rice_errors(self) -> None:
        for method in ("rice.plan", "rice.apply", "rice.download"):
            with self.subTest(method=method):
                with self.assertRaises(ApiError):
                    self.api.handle(method, {"id": "inconnu"})
        with self.assertRaises(ApiError):
            self.api.handle("rice.plan", {"id": "../bad"})

    def test_apply_without_detected_config_returns_user_error(self) -> None:
        repo = config.downloads_dir() / "demo-rice" / "repo"
        write(repo / "README.md", "rien\n")
        state = {
            "version": 1,
            "downloads": {
                "demo-rice": {
                    "id": "demo-rice",
                    "path": str(repo),
                    "downloadedAt": config.now_iso(),
                    "sizeBytes": 1,
                    "repoUrl": self.rice["repoUrl"],
                    "rice": {"id": "demo-rice", "title": "Démo", "wm": "Hyprland", "displayTitle": "[Hyprland] Démo"},
                }
            },
        }
        config.atomic_write_json(config.state_path(), state)
        self.api.manager.reload()
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("rice.apply", {"id": "demo-rice"})
        self.assertIn("Aucune configuration", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
