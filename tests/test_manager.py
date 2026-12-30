"""Tests du gestionnaire : plan, application, sauvegarde, restauration, ZIP."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from ricehub import config
from ricehub.manager import ManagerError, RiceManager, build_plan

RICE = {"id": "demo-rice", "displayTitle": "[Hyprland] Démo", "wm": "Hyprland", "title": "Démo"}


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class ManagerTestCase(unittest.TestCase):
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
        config.ensure_dirs()

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def register_download(self, repo_dir: Path, rice: dict | None = None) -> RiceManager:
        """Simule un rice déjà téléchargé dans l'état local."""
        rice = dict(rice or RICE)
        manager = RiceManager()
        state = config.load_json(config.state_path(), {"version": 1})
        downloads = state.setdefault("downloads", {})
        downloads[rice["id"]] = {
            "id": rice["id"],
            "path": str(repo_dir),
            "downloadedAt": config.now_iso(),
            "sizeBytes": 1,
            "repoUrl": rice.get("repoUrl") or "https://github.com/owner/repo",
            "rice": {k: rice.get(k) for k in ("id", "wm", "title", "displayTitle")},
        }
        config.atomic_write_json(config.state_path(), state)
        manager.reload()
        return manager


class BuildPlanTests(ManagerTestCase):
    def test_dotconfig_repo_targets_dotfiles_and_ignores_dangerous_bits(self) -> None:
        repo = self.root / "repo"
        write(repo / ".config/hypr/hyprland.conf", "monitor=,preferred,auto,1\n")
        write(repo / ".config/rofi/config.rasi", "x\n")
        write(repo / ".config/ricehub/state.json", "{}")
        write(repo / ".zshrc", "export X=1\n")
        write(repo / "install.sh", "#!/bin/sh\n")
        (repo / ".config/hypr/linked.conf").symlink_to("/etc/passwd")
        write(repo / "README.md", "hello\n")

        plan = build_plan(repo, "r1")
        targets = {i["targetRel"]: i for i in plan["items"]}
        self.assertEqual(set(targets), {".config/hypr", ".config/rofi", ".zshrc"})
        self.assertEqual(plan["root"], ".")
        self.assertEqual(plan["mode"], "dotconfig")
        self.assertEqual(plan["fileCount"], 3)  # le lien symbolique n'est pas compté
        self.assertEqual(targets[".config/hypr"]["source"], ".config/hypr")
        self.assertEqual(targets[".config/hypr"]["files"], 1)
        self.assertEqual(plan["scripts"], ["install.sh"])
        self.assertTrue(any("ricehub" in w for w in plan["warnings"]))
        self.assertTrue(any("scripts" in w for w in plan["warnings"]))
        self.assertEqual(plan["conflicts"], 0)

    def test_dotconfig_with_xresources_and_local_share(self) -> None:
        repo = self.root / "repo"
        write(repo / ".config/bspwm/bspwmrc", "x\n")
        write(repo / ".Xresources.d/colors", "*background: #000\n")
        write(repo / ".local/share/backgrounds/exodia/wall.png", "png")
        plan = build_plan(repo, "r1b")
        self.assertEqual(
            {i["targetRel"] for i in plan["items"]},
            {".config/bspwm", ".Xresources.d", ".local"},
        )

    def test_nested_dotfiles_folder_is_preferred(self) -> None:
        repo = self.root / "repo"
        write(repo / "dotfiles/.config/niri/config.kdl", "x\n")
        write(repo / "dotfiles/.config/sway/config", "y\n")
        write(repo / "dotfiles/.bashrc", "z\n")
        write(repo / "screenshots/shot.png", "png")
        plan = build_plan(repo, "r2")
        self.assertEqual(plan["root"], "dotfiles")
        self.assertEqual({i["targetRel"] for i in plan["items"]}, {".config/niri", ".config/sway", ".bashrc"})
        self.assertEqual(plan["fileCount"], 2 + 1)

    def test_bare_known_directories_go_to_config(self) -> None:
        repo = self.root / "repo"
        write(repo / "hypr/hyprland.conf", "a\n")
        write(repo / "kitty/kitty.conf", "b\n")
        write(repo / "starship.toml", "c\n")
        write(repo / "README.md", "d\n")
        write(repo / "random.md", "e\n")
        plan = build_plan(repo, "r3")
        self.assertEqual(plan["mode"], "bare")
        kinds = {i["targetRel"]: i["kind"] for i in plan["items"]}
        self.assertEqual(kinds, {".config/hypr": "dir", ".config/kitty": "dir", ".config/starship.toml": "file"})

    def test_only_home_dotfiles(self) -> None:
        repo = self.root / "repo"
        write(repo / ".zshrc", "x\n")
        write(repo / ".gitconfig", "y\n")
        write(repo / "notes.txt", "z")
        plan = build_plan(repo, "r4")
        self.assertEqual({i["targetRel"] for i in plan["items"]}, {".zshrc", ".gitconfig"})

    def test_unrecognized_repo_has_no_items_and_warns(self) -> None:
        repo = self.root / "repo"
        write(repo / "README.md", "x\n")
        write(repo / "docs/index.md", "y\n")
        plan = build_plan(repo, "r5")
        self.assertEqual(plan["items"], [])
        self.assertTrue(any("Aucune configuration" in w for w in plan["warnings"]))

    def test_stow_style_collection_merges_components(self) -> None:
        repo = self.root / "repo"
        write(repo / "hyprland/.config/hypr/hyprland.conf", "a\n")
        write(repo / "waybar/.config/waybar/config.jsonc", "b\n")
        write(repo / "syshud/.config/sys64/hud/hud.conf", "c\n")
        write(repo / "sysmenu/.config/sys64/menu/menu.conf", "d\n")
        write(repo / "binaries/.local/bin/tool", "#!/bin/sh\n")
        write(repo / "wallpapers/w.png", "png")
        write(repo / "README.md", "x")
        plan = build_plan(repo, "r8")
        self.assertEqual(plan["mode"], "collection")
        self.assertEqual(plan["root"], ".")
        targets = {i["targetRel"] for i in plan["items"]}
        self.assertEqual(
            targets,
            {".config/hypr", ".config/waybar", ".config/sys64/hud", ".config/sys64/menu", ".local"},
        )
        self.assertEqual(plan["fileCount"], 5)
        self.assertTrue(any("collection" in w for w in plan["warnings"]))

    def test_collection_file_clash_keeps_first_and_warns(self) -> None:
        repo = self.root / "repo"
        write(repo / "aaa/.config/app/config.toml", "first")
        write(repo / "bbb/.config/app/config.toml", "second")
        write(repo / "aaa/.config/other/x", "x")
        write(repo / "bbb/.config/other/y", "y")
        plan = build_plan(repo, "r9")
        self.assertEqual(plan["mode"], "collection")
        app = [i for i in plan["items"] if i["targetRel"].startswith(".config/app")]
        self.assertEqual(len(app), 1)
        self.assertEqual(app[0]["source"], "aaa/.config/app/config.toml")
        self.assertTrue(any(".config/app/config.toml" in w for w in plan["warnings"]))

    def test_conflicts_are_reported(self) -> None:
        repo = self.root / "repo"
        write(repo / ".config/hypr/hyprland.conf", "new\n")
        write(repo / ".config/hypr/other.conf", "new\n")
        write(repo / ".zshrc", "new\n")
        write(self.home / ".config/hypr/hyprland.conf", "old\n")
        write(self.home / ".zshrc", "old\n")
        plan = build_plan(repo, "r1")
        hypr = next(i for i in plan["items"] if i["targetRel"] == ".config/hypr")
        zshrc = next(i for i in plan["items"] if i["targetRel"] == ".zshrc")
        self.assertEqual(hypr["conflicts"], 1)
        self.assertTrue(hypr["conflict"])
        self.assertEqual(zshrc["conflicts"], 1)
        self.assertEqual(plan["conflicts"], 2)

    def test_type_conflicts_file_vs_directory(self) -> None:
        repo = self.root / "repo"
        write(repo / ".config/hypr/hyprland.conf", "a\n")
        write(repo / ".config/waybar/config.jsonc", "b\n")
        write(self.home / ".config/hypr", "fichier bloquant le dossier")
        (self.home / ".config/waybar").mkdir(parents=True)
        (self.home / ".config/waybar/config.jsonc").mkdir()
        write(self.home / ".config/waybar/config.jsonc/inner", "inner")
        plan = build_plan(repo, "r1")
        hypr = next(i for i in plan["items"] if i["targetRel"] == ".config/hypr")
        bar = next(i for i in plan["items"] if i["targetRel"] == ".config/waybar")
        self.assertTrue(hypr["conflict"])
        self.assertTrue(bar["conflict"])


class ApplyRestoreTests(ManagerTestCase):
    def _setup_repo(self) -> Path:
        repo = self.root / "downloaded"
        write(repo / ".config/hypr/hyprland.conf", "monitor=,preferred,auto,1\n")
        write(repo / ".config/rofi/config.rasi", "x\n")
        write(repo / ".config/waybar/config.jsonc", "{}\n")
        write(repo / ".zshrc", "export X=1\n")
        write(repo / "install.sh", "#!/bin/sh\n")
        return repo

    def test_apply_backs_up_and_restore_is_exact(self) -> None:
        repo = self._setup_repo()
        write(self.home / ".config/hypr/hyprland.conf", "OLD HYPR\n")
        write(self.home / ".config/hypr/extra.conf", "KEEP ME\n")
        write(self.home / ".zshrc", "OLD ZSHRC\n")
        write(self.home / "README.txt", "user file")
        manager = self.register_download(repo)

        plan = manager.plan_for(RICE)
        self.assertTrue(plan["downloaded"])
        hypr = next(i for i in plan["items"] if i["targetRel"] == ".config/hypr")
        self.assertEqual(hypr["conflicts"], 1)  # extra.conf n'est pas un conflit

        result = manager.apply(RICE)
        self.assertEqual(result["fileCount"], 4)
        self.assertEqual(result["replacedCount"], 2)
        self.assertEqual(result["createdCount"], 2)
        self.assertEqual((self.home / ".config/hypr/hyprland.conf").read_text(), "monitor=,preferred,auto,1\n")
        self.assertEqual((self.home / ".config/hypr/extra.conf").read_text(), "KEEP ME\n")
        self.assertEqual((self.home / ".config/rofi/config.rasi").read_text(), "x\n")
        self.assertEqual((self.home / ".zshrc").read_text(), "export X=1\n")
        self.assertEqual((self.home / "README.txt").read_text(), "user file")

        state = manager.public_state()
        self.assertIn(RICE["id"], state["applied"])
        self.assertEqual(len(state["backups"]), 1)
        self.assertEqual(state["backups"][0]["status"], "active")

        manifest = json.loads((config.backups_dir() / result["backupId"] / "manifest.json").read_text())
        self.assertEqual(manifest["status"], "active")
        self.assertTrue(any(e["path"] == ".config/hypr/hyprland.conf" and e["existed"] for e in manifest["entries"]))
        self.assertIn(".config/rofi", manifest["createdDirs"])

        restored = manager.restore_backup(result["backupId"])
        self.assertEqual(restored["restoredCount"], 2)
        self.assertEqual(restored["removedCount"], 2)
        self.assertEqual((self.home / ".config/hypr/hyprland.conf").read_text(), "OLD HYPR\n")
        self.assertEqual((self.home / ".config/hypr/extra.conf").read_text(), "KEEP ME\n")
        self.assertFalse((self.home / ".config/rofi").exists())
        self.assertFalse((self.home / ".config/waybar").exists())
        self.assertTrue((self.home / ".config/hypr").is_dir())
        self.assertEqual((self.home / ".zshrc").read_text(), "OLD ZSHRC\n")
        state = manager.public_state()
        self.assertNotIn(RICE["id"], state["applied"])
        self.assertEqual(state["backups"][0]["status"], "restored")

        with self.assertRaises(ManagerError):
            manager.restore_backup(result["backupId"])  # déjà restaurée
        with self.assertRaises(ManagerError):
            manager.restore_backup("../evil")

    def test_apply_into_empty_home_then_restore_leaves_it_empty(self) -> None:
        repo = self._setup_repo()
        manager = self.register_download(repo)
        result = manager.apply(RICE)
        self.assertTrue((self.home / ".config/rofi/config.rasi").exists())
        manager.restore_backup(result["backupId"])
        left = sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*"))
        self.assertEqual(left, [])
        self.assertFalse((self.home / ".config").exists())

    def test_redownload_keeps_applied_state_and_backup(self) -> None:
        rice = {
            "id": "hosted-rice",
            "displayTitle": "[Hyprland] Hébergé",
            "wm": "Hyprland",
            "title": "Hébergé",
            "repoUrl": "https://github.com/owner/repo",
            "configUrl": "https://github.com/Liamoulee/RiceHub-Data/tree/main/hypr/hosted",
        }
        manager = RiceManager()

        def fake_clone(_target, repo_tmp, _tmp):
            write(Path(repo_tmp) / ".config/hypr/hyprland.conf", "monitor=,preferred,auto,1\n")

        with mock.patch.object(RiceManager, "_sparse_clone_subdir", side_effect=fake_clone):
            entry = manager.download(rice)
            result = manager.apply(rice)
            self.assertIn(rice["id"], manager.public_state()["applied"])
            self.assertTrue(Path(entry["path"]).is_dir())

            manager.download(rice)

        state = manager.public_state()
        self.assertIn(rice["id"], state["applied"])
        self.assertEqual(state["applied"][rice["id"]]["backupId"], result["backupId"])
        self.assertEqual(state["backups"][0]["status"], "active")
        restored = manager.restore_backup(result["backupId"])
        self.assertEqual(restored["removedCount"], 1)
        self.assertFalse((self.home / ".config/hypr/hyprland.conf").exists())

    def test_apply_without_any_config_raises(self) -> None:
        repo = self.root / "empty-repo"
        write(repo / "README.md", "rien\n")
        manager = self.register_download(repo)
        with self.assertRaises(ManagerError) as ctx:
            manager.apply(RICE)
        self.assertIn("Aucune configuration", str(ctx.exception))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_symlink_conflict_is_replaced_without_touching_target(self) -> None:
        repo = self.root / "basic"
        write(repo / ".zshrc", "export X=1\n")
        write(self.home / "realdir/inside.txt", "inside")
        (self.home / ".zshrc").symlink_to("realdir/inside.txt")
        manager = self.register_download(repo)
        result = manager.apply(RICE)
        zshrc = self.home / ".zshrc"
        self.assertTrue(zshrc.is_file() and not zshrc.is_symlink())
        self.assertEqual(zshrc.read_text(), "export X=1\n")
        self.assertEqual((self.home / "realdir/inside.txt").read_text(), "inside")
        manager.restore_backup(result["backupId"])
        self.assertTrue(zshrc.is_symlink())
        self.assertEqual(os.readlink(zshrc), "realdir/inside.txt")
        self.assertEqual((self.home / "realdir/inside.txt").read_text(), "inside")

    def test_file_and_directory_type_conflicts_restore(self) -> None:
        repo = self.root / "types"
        write(repo / ".config/hypr/hyprland.conf", "new\n")
        write(repo / ".config/waybar/config.jsonc", "{}\n")
        write(self.home / ".config/hypr", "I am a file where a dir should go\n")
        (self.home / ".config/waybar/config.jsonc").mkdir(parents=True)
        write(self.home / ".config/waybar/config.jsonc/inner", "inner")
        manager = self.register_download(repo)
        result = manager.apply(RICE)
        self.assertEqual((self.home / ".config/hypr/hyprland.conf").read_text(), "new\n")
        self.assertEqual((self.home / ".config/waybar/config.jsonc").read_text(), "{}\n")
        manager.restore_backup(result["backupId"])
        self.assertTrue((self.home / ".config/hypr").is_file())
        self.assertTrue((self.home / ".config/waybar/config.jsonc").is_dir())
        self.assertEqual((self.home / ".config/waybar/config.jsonc/inner").read_text(), "inner")

    def test_mid_apply_failure_rolls_back_everything(self) -> None:
        repo = self._setup_repo()
        write(self.home / ".zshrc", "OLD\n")
        manager = self.register_download(repo)
        backups_before = sorted(p.name for p in config.backups_dir().iterdir())
        real_copy = shutil.copy2
        calls = {"n": 0}

        def flaky_copy(src, dst, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 3:
                raise OSError("disque plein simulé")
            return real_copy(src, dst, *args, **kwargs)

        with mock.patch("ricehub.manager.shutil.copy2", side_effect=flaky_copy):
            with self.assertRaises(ManagerError) as ctx:
                manager.apply(RICE)
        self.assertIn("annulées", str(ctx.exception))
        self.assertEqual((self.home / ".zshrc").read_text(), "OLD\n")
        left = sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*"))
        self.assertEqual(left, [".zshrc"])
        state = manager.public_state()
        self.assertNotIn(RICE["id"], state["applied"])
        self.assertEqual(state["backups"], [])
        self.assertEqual(sorted(p.name for p in config.backups_dir().iterdir()), backups_before)

    def test_favorites_toggle_and_validation(self) -> None:
        manager = RiceManager()
        state = manager.toggle_favorite("abc-123")
        self.assertEqual(state["favorites"], ["abc-123"])
        state = manager.toggle_favorite("abc-123", False)
        self.assertEqual(state["favorites"], [])
        with self.assertRaises(ManagerError):
            manager.toggle_favorite("../bad")

    def test_favorites_rejects_non_string_ids(self) -> None:
        manager = RiceManager()
        for bad in (None, 3, ""):
            with self.subTest(bad=bad):
                with self.assertRaises(ManagerError):
                    manager.toggle_favorite(bad)

    def test_remove_deletes_download_and_applied_state(self) -> None:
        repo = config.downloads_dir() / "demo-rice" / "repo"
        write(repo / ".config/hypr/hyprland.conf", "monitor=,preferred,auto,1\n")
        manager = self.register_download(repo)
        result = manager.apply(RICE)
        entry_path = Path(manager.public_state()["downloads"][RICE["id"]]["path"])
        self.assertTrue(entry_path.is_dir())

        manager.remove(RICE["id"])

        state = manager.public_state()
        self.assertNotIn(RICE["id"], state["downloads"])
        self.assertNotIn(RICE["id"], state["applied"])
        self.assertFalse(entry_path.exists())
        self.assertEqual(state["backups"][0]["id"], result["backupId"])
        self.assertIn(RICE["id"], state["favorites"] + [RICE["id"]])
        # Backup can still be restored after removal, and the applied files are cleaned up.
        restored = manager.restore_backup(result["backupId"])
        self.assertEqual(restored["removedCount"], 1)
        self.assertFalse((self.home / ".config/hypr/hyprland.conf").exists())

        with self.assertRaises(ManagerError):
            manager.remove(RICE["id"])
        with self.assertRaises(ManagerError):
            manager.remove("../evil")
        with self.assertRaises(ManagerError):
            manager.remove("..")

    def test_download_refuses_non_repo_urls(self) -> None:
        manager = RiceManager()
        for url in ("https://catppuccin.com/", "https://i.ibb.co/x/y.png", None):
            rice = {"id": "site", "title": "x", "wm": "Test", "repoUrl": url}
            with self.subTest(url=url):
                with self.assertRaises(ManagerError) as ctx:
                    manager.download(rice)
                self.assertIn("configurations téléchargeables", str(ctx.exception))


class ConfigDownloadTests(ManagerTestCase):
    def test_download_uses_sparse_checkout_for_hosted_configs(self) -> None:
        manager = RiceManager()
        rice = {
            "id": "cfg-rice",
            "wm": "Hyprland",
            "title": "Config hébergée",
            "displayTitle": "[Hyprland] Config hébergée",
            "repoUrl": "https://github.com/original/dots",
            "configUrl": "https://github.com/Liamoulee/RiceHub-Data/tree/HEAD/hyprland/mono/configs",
        }
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if len(cmd) > 1 and cmd[1] == "clone":
                clone_dir = Path(cmd[-1])
                write(clone_dir / "hyprland/mono/configs/.config/kitty/kitty.conf", "font_size 12\n")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch("ricehub.manager.shutil.which", return_value="/usr/bin/git"), \
                mock.patch("ricehub.manager.subprocess.run", side_effect=fake_run), \
                mock.patch.object(manager, "_download_github_zip", side_effect=AssertionError("archive externe inattendue")):
            entry = manager.download(rice)

        self.assertEqual(calls[0][1], "clone")
        self.assertIn("--filter=blob:none", calls[0])
        self.assertEqual(calls[1][1:3], ["-C", calls[1][2]])
        self.assertIn("sparse-checkout", calls[2])
        self.assertIn("hyprland/mono/configs", calls[2])
        repo_dir = Path(entry["path"])
        self.assertEqual((repo_dir / ".config/kitty/kitty.conf").read_text(), "font_size 12\n")
        self.assertFalse((repo_dir / "hyprland").exists())
        self.assertEqual(entry["rice"]["configUrl"], rice["configUrl"])
        self.assertEqual(entry["repoUrl"], rice["repoUrl"])


class ZipExtractionTests(ManagerTestCase):
    def _zip(self, name: str, entries: list[tuple[str, str, int | None]]) -> Path:
        path = self.root / f"{name}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for entry_name, content, mode in entries:
                info = zipfile.ZipInfo(entry_name)
                if mode is not None:
                    info.external_attr = mode << 16
                archive.writestr(info, content)
        return path

    def test_top_folder_stripped_symlinks_skipped_permissions_kept(self) -> None:
        archive = self._zip(
            "good",
            [
                ("repo-main/.config/hypr/hyprland.conf", "x", None),
                ("repo-main/README.md", "readme", None),
                ("repo-main/run.sh", "#!/bin/sh\n", 0o100755),
                ("repo-main/link", "/etc/passwd", 0o120777),
            ],
        )
        dest = self.root / "out"
        RiceManager()._extract_zip(archive, dest)
        self.assertEqual((dest / ".config/hypr/hyprland.conf").read_text(), "x")
        self.assertEqual((dest / "README.md").read_text(), "readme")
        self.assertTrue((dest / "run.sh").stat().st_mode & 0o111)
        self.assertFalse((dest / "link").exists())

    def test_dangerous_archives_are_refused(self) -> None:
        cases = {
            "slip": [("repo/../../evil.txt", "x", None)],
            "absolute": [("/tmp/evil-ricehub.txt", "x", None)],
            "windows": [("C:/evil.txt", "x", None)],
        }
        for name, entries in cases.items():
            with self.subTest(case=name):
                archive = self._zip(name, entries)
                with self.assertRaises(ManagerError):
                    RiceManager()._extract_zip(archive, self.root / f"out-{name}")
                self.assertFalse((self.root / "evil.txt").exists())
                self.assertFalse(Path("/tmp/evil-ricehub.txt").exists())


if __name__ == "__main__":
    unittest.main()
