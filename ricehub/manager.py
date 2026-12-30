"""Download, plan, apply and restore Linux rices safely.

Design rules:
* archives are extracted with zip-slip / symlink / size protections;
* apply only ever writes inside the user's home directory;
* every existing file that would be overwritten is backed up first;
* repository install scripts are never executed automatically.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import zipfile
from datetime import datetime
from pathlib import PurePosixPath
from pathlib import Path
from typing import Any, Callable

from . import config
from .github import GitHubClient, HttpError, NetworkError, clone_target, parse_github_url

ProgressCallback = Callable[[dict[str, Any]], None]

MAX_ARCHIVE_BYTES = 400 * 1024 * 1024
MAX_EXTRACT_BYTES = 500 * 1024 * 1024
MAX_EXTRACT_FILES = 12000
MAX_BACKUPS = 25
ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
BACKUP_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")

IGNORED_NAMES = {
    ".git",
    ".github",
    ".gitlab",
    "node_modules",
    "__pycache__",
    ".DS_Store",
    ".gitkeep",
    "Thumbs.db",
    ".idea",
    ".vscode",
    "__MACOSX",
}

HOME_DIR_NAMES = {
    "dotfiles",
    "dots",
    ".dotfiles",
    "home",
    "rice",
    "rices",
    "rice-dotfiles",
    "config-files",
    "dotfiles-linux",
    "my-dotfiles",
}

# Folders that live in ~/.config and can be mapped from a repo root that does
# not use an explicit .config folder.
KNOWN_CONFIG_DIRS = {
    "hypr", "waybar", "wofi", "rofi", "kitty", "alacritty", "foot", "wezterm",
    "ghostty", "nvim", "fish", "zsh", "bash", "sway", "swaync", "swaylock",
    "swayidle", "swaybg", "niri", "bspwm", "sxhkd", "polybar", "dunst", "picom",
    "qtile", "i3", "dwm", "awesome", "openbox", "xfce4", "xfconf", "starship",
    "fastfetch", "neofetch", "cava", "mpv", "yazi", "lf", "ranger", "tmux",
    "quickshell", "eww", "ags", "fuzzel", "mako", "wlogout", "gtk-3.0",
    "gtk-4.0", "fontconfig", "pipewire", "wireplumber", "electron", "qutebrowser",
    "helix", "kak", "micro", "btop", "htop", "zellij", "zathura", "imv", "nsxiv",
    "spicetify", "vesktop", "discord", "waybar", "walker", "anyrun", "tofi",
    "sheldon", "p10k", "oh-my-zsh", "zed", "rio", "tabby", "tilix", "urxvt",
    "rxvt", "gammastep", "redshift", "wlsunset", "hyprpanel", "matugen",
    "wallust", "pywal", "wal", "lf", "ncmpcpp", "mpd", "rtorrent", "newsboat",
    "lazygit", "gitui", "bat", "delta", "bottom", "yabai", "sketchybar",
    "noctalia", "caelestia", "illogical-impulse", "matugen", "swappy", "satty",
    "grim", "slurp", "hyprshot", "wl-clipboard", "clipse", "copyq", "dolphin",
    "kde", "plasma", "noctalia-shell", "quickshell",
}

KNOWN_CONFIG_FILES = {
    "starship.toml": ".config/starship.toml",
    "mimeapps.list": ".config/mimeapps.list",
    "user-dirs.dirs": ".config/user-dirs.dirs",
}

HOME_DOTFILES_ALLOWED = {
    ".bashrc", ".bash_profile", ".bash_login", ".bash_logout", ".profile",
    ".zshrc", ".zprofile", ".zshenv", ".zlogin", ".zlogout", ".inputrc",
    ".Xresources", ".Xresources.d", ".Xdefaults", ".xinitrc", ".xprofile", ".gtkrc-2.0",
    ".gitconfig", ".gitignore_global", ".tmux.conf", ".vimrc", ".gvimrc",
    ".ideavimrc", ".p10k.zsh", ".oh-my-zsh", ".local", ".icons", ".themes",
    ".fonts", ".npmrc", ".editorconfig", ".wgetrc", ".curlrc",
}

SCRIPT_NAME_RE = re.compile(r"^(install|setup|bootstrap|deploy|apply|uninstall)([._-].*)?(\.(sh|bash|zsh|fish))?$", re.I)
NOISE_TOP_NAMES = {"readme.md", "license", "licence", "license.md", "changelog.md", "contributing.md"}


class ManagerError(Exception):
    """A user-facing download/apply/restore error."""


def _now_backup_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def _is_noise(name: str) -> bool:
    return name in IGNORED_NAMES or name == ".gitkeep"


def _children(path: Path) -> list[Path]:
    try:
        items = [p for p in path.iterdir() if not _is_noise(p.name)]
    except OSError:
        return []
    return sorted(items, key=lambda p: p.name.lower())


def _known_dir(child: Path) -> bool:
    return child.is_dir() and not child.is_symlink() and child.name.lower() in KNOWN_CONFIG_DIRS


def _known_file(child: Path) -> bool:
    return child.is_file() and not child.is_symlink() and child.name.lower() in KNOWN_CONFIG_FILES


def _dir_stats(path: Path) -> tuple[int, int]:
    """Count regular files and bytes under *path*, ignoring symlinks and VCS noise."""
    if path.is_symlink():
        return 0, 0
    if path.is_file():
        try:
            return 1, path.stat().st_size
        except OSError:
            return 0, 0
    files = 0
    total = 0
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        base = Path(dirpath)
        dirnames[:] = [
            d for d in dirnames
            if d not in IGNORED_NAMES and not (base / d).is_symlink()
        ]
        for name in filenames:
            file_path = base / name
            if file_path.is_symlink() or name in (".DS_Store", "Thumbs.db"):
                continue
            try:
                total += file_path.stat().st_size
                files += 1
            except OSError:
                continue
    return files, total


def _iter_source_files(source: Path) -> list[Path]:
    if source.is_symlink():
        return []
    if source.is_file():
        return [source]
    result: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(source, followlinks=False):
        base = Path(dirpath)
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in IGNORED_NAMES and not (base / d).is_symlink()
        )
        for name in sorted(filenames):
            if name in (".DS_Store", "Thumbs.db"):
                continue
            file_path = base / name
            if not file_path.is_symlink():
                result.append(file_path)
    return result


def _evaluate_home(home_root: Path, repo_root: Path) -> dict[str, Any]:
    children = _children(home_root)
    mode: str | None = None
    config_entries: list[Path] = []
    bare_entries: list[Path] = []
    score = 0

    dotconfig = home_root / ".config"
    if dotconfig.is_dir() and not dotconfig.is_symlink():
        cc = [c for c in _children(dotconfig) if not c.name.startswith(".")]
        if cc:
            mode = "dotconfig"
            config_entries = cc
            score += 100 + min(len(cc), 15)

    if mode is None:
        cfg = home_root / "config"
        if cfg.is_dir() and not cfg.is_symlink():
            cc = [c for c in _children(cfg) if not c.name.startswith(".") and c.name.lower() not in NOISE_TOP_NAMES]
            known = [c for c in cc if _known_dir(c) or _known_file(c)]
            if known:
                mode = "config"
                config_entries = cc
                score += 72 + min(len(cc), 15) + min(len(known), 10)

    if mode is None:
        known_dirs = [c for c in children if _known_dir(c)]
        known_files = [c for c in children if _known_file(c)]
        if known_dirs or known_files:
            mode = "bare"
            bare_entries = known_dirs + known_files
            score += 35 + 5 * len(known_dirs) + 3 * len(known_files)

    home_entries = [c for c in children if c.name in HOME_DOTFILES_ALLOWED]
    if home_entries:
        score += 4 * min(len(home_entries), 8)

    depth = len(home_root.relative_to(repo_root).parts)
    if home_root != repo_root and home_root.name.lower() in HOME_DIR_NAMES:
        score += 8

    return {
        "path": home_root,
        "depth": depth,
        "mode": mode,
        "config_entries": config_entries,
        "bare_entries": bare_entries,
        "home_entries": home_entries,
        "score": score,
        "preferred": home_root != repo_root and home_root.name.lower() in HOME_DIR_NAMES,
    }


def _merge_collection_mappings(
    raw: list[tuple[Path, str, str]],
    repo_root: Path,
    warnings: list[str],
) -> list[tuple[Path, str, str]]:
    """Merge mappings of a Stow-style collection that target the same path.

    When two component folders both provide ``.config/foo`` (for example
    ``syshud/.config/sys64/hud`` and ``sysmenu/.config/sys64/menu``), the two
    directories are expanded one level and regrouped so every file keeps its
    place. Only a real file/file or file/directory clash keeps the first one.
    """
    pending: dict[str, list[tuple[Path, str, str]]] = {}
    for src, rel, kind in raw:
        pending.setdefault(rel, []).append((src, rel, kind))
    final: list[tuple[Path, str, str]] = []
    while pending:
        rel = sorted(pending)[0]
        group = pending.pop(rel)
        if len(group) == 1:
            final.append(group[0])
            continue
        if all(src.is_dir() and not src.is_symlink() for src, _rel, _kind in group):
            expanded = False
            for src, _rel, _kind in group:
                for child in _children(src):
                    if child.is_symlink():
                        continue
                    child_rel = f"{rel}/{child.name}"
                    pending.setdefault(child_rel, []).append(
                        (child, child_rel, "dir" if child.is_dir() else "file")
                    )
                    expanded = True
            if expanded:
                continue
            # Every colliding folder is empty: nothing to copy.
            continue
        winner = group[0]
        try:
            pkg = winner[0].relative_to(repo_root).parts[0]
        except ValueError:
            pkg = "?"
        warnings.append(f"Plusieurs dossiers du dépôt fournissent {rel} : celui de « {pkg} » a été retenu.")
        final.append(winner)
    return final


def build_plan(repo_root: Path, rice_id: str) -> dict[str, Any]:
    """Inspect a downloaded repository and propose a safe mapping to $HOME."""
    repo_root = Path(repo_root)
    warnings: list[str] = []
    scripts: list[str] = []

    for child in _children(repo_root):
        if child.is_file() and SCRIPT_NAME_RE.match(child.name):
            scripts.append(child.name)

    root_eval = _evaluate_home(repo_root, repo_root)
    candidates: list[dict[str, Any]] = [root_eval]
    child_candidates: list[dict[str, Any]] = []
    for child in _children(repo_root):
        if child.is_dir() and not child.is_symlink() and child.name.lower() not in IGNORED_NAMES:
            evaluation = _evaluate_home(child, repo_root)
            # Only consider nested folders that actually contain dotfiles material.
            if evaluation["mode"] is not None or evaluation["home_entries"]:
                child_candidates.append(evaluation)
                candidates.append(evaluation)

    # GNU Stow–style collections (one folder per component, each holding its
    # own .config/<app> or home dotfiles) are merged instead of picking only
    # the "best" component.
    package_candidates = [c for c in child_candidates if c["mode"] in ("dotconfig", "config")]
    collection_mode = root_eval["mode"] not in ("dotconfig", "config") and len(package_candidates) >= 2

    if collection_mode:
        best = root_eval
        home_root: Path = repo_root
        mode: str | None = "collection"
        home_entries: list[Path] = list(root_eval["home_entries"])
        for package in child_candidates:
            for child in _children(package["path"]):
                if child.is_file() and SCRIPT_NAME_RE.match(child.name) and child.name not in scripts:
                    scripts.append(child.name)
    else:
        best = max(
            candidates,
            key=lambda c: (c["score"], 1 if c["preferred"] else 0, -c["depth"], -len(str(c["path"]))),
        )
        home_root = best["path"]
        mode = best["mode"]
        home_entries = best["home_entries"]

        for child in _children(home_root):
            if child.is_file() and SCRIPT_NAME_RE.match(child.name) and child.name not in scripts:
                scripts.append(child.name)

    # (source_abs, target_rel_under_home, kind)
    mappings: list[tuple[Path, str, str]] = []

    if mode == "collection":
        raw_mappings: list[tuple[Path, str, str]] = []
        for package in child_candidates:
            for child in package["config_entries"]:
                if child.name.lower() == "ricehub":
                    warnings.append("Le dossier .config/ricehub du dépôt a été ignoré pour ne pas écraser RiceHub.")
                    continue
                if child.is_symlink():
                    continue
                rel = f".config/{child.name}"
                raw_mappings.append((child, rel, "dir" if child.is_dir() else "file"))
            home_entries.extend(package["home_entries"])
        mappings.extend(_merge_collection_mappings(raw_mappings, repo_root, warnings))
        warnings.append(
            f"Dépôt de type collection : les configurations de {len(package_candidates)} composant(s) "
            "ont été fusionnées vers ~/.config."
        )
    elif mode in ("dotconfig", "config"):
        for child in best["config_entries"]:
            target_name = child.name
            if target_name.lower() == "ricehub":
                warnings.append("Le dossier .config/ricehub du dépôt a été ignoré pour ne pas écraser RiceHub.")
                continue
            rel = f".config/{target_name}"
            if child.is_dir():
                mappings.append((child, rel, "dir"))
            elif child.is_file():
                mappings.append((child, f".config/{target_name}", "file"))
    elif mode == "bare":
        for child in best["bare_entries"]:
            if _known_dir(child):
                mappings.append((child, f".config/{child.name}", "dir"))
            elif _known_file(child):
                target = KNOWN_CONFIG_FILES[child.name.lower()]
                mappings.append((child, target, "file"))

    for child in home_entries:
        if child.name == ".gitkeep":
            continue
        rel = child.name.lstrip("/")
        if child.name in (".bashrc", ".zshrc", ".profile", ".gitconfig", ".vimrc", ".tmux.conf",
                          ".bash_profile", ".zprofile", ".zshenv", ".inputrc", ".Xresources", ".Xresources.d",
                          ".Xdefaults", ".xinitrc", ".xprofile", ".gtkrc-2.0", ".ideavimrc",
                          ".p10k.zsh", ".npmrc", ".editorconfig") or child.is_dir():
            mappings.append((child, rel, "dir" if child.is_dir() else "file"))

    if mode == "dotconfig":
        root_known = [c.name for c in _children(home_root) if _known_dir(c)]
        if root_known:
            shown = ", ".join(root_known[:4]) + ("…" if len(root_known) > 4 else "")
            warnings.append(
                f"Un dossier .config a été trouvé : les dossiers {shown} situés à la racine n'ont pas été copiés en double."
            )

    items: list[dict[str, Any]] = []
    seen_targets: set[str] = set()
    total_files = 0
    total_bytes = 0
    total_conflicts = 0
    dest_home = config.target_home()

    for source_path, target_rel, kind in mappings:
        if target_rel in seen_targets:
            continue
        seen_targets.add(target_rel)
        if source_path.is_symlink():
            continue
        files = _iter_source_files(source_path)
        if not files:
            continue
        file_count = 0
        size = 0
        conflicts = 0
        for file_path in files:
            try:
                size += file_path.stat().st_size
            except OSError:
                continue
            file_count += 1
            if kind == "dir":
                rel_inside = file_path.relative_to(source_path).as_posix()
                dest_file = dest_home / target_rel / rel_inside
            else:
                dest_file = dest_home / target_rel
            if dest_file.exists() or dest_file.is_symlink():
                conflicts += 1
        if file_count == 0:
            continue
        # A directory replacing a file (or the opposite) is a conflict too.
        dest_root = dest_home / target_rel
        if kind == "dir" and (dest_root.is_file() or dest_root.is_symlink()):
            conflicts = max(conflicts, 1)
        if kind == "file" and dest_root.is_dir() and not dest_root.is_symlink():
            conflicts = max(conflicts, 1)
        total_files += file_count
        total_bytes += size
        total_conflicts += conflicts
        items.append(
            {
                "source": source_path.relative_to(repo_root).as_posix(),
                "target": "~/" + target_rel,
                "targetRel": target_rel,
                "kind": kind,
                "files": file_count,
                "bytes": size,
                "conflict": conflicts > 0,
                "conflicts": conflicts,
            }
        )

    items.sort(key=lambda item: item["target"])
    if not items:
        warnings.insert(
            0,
            "Aucune configuration reconnue n'a été détectée. RiceHub cherche un dossier .config, "
            "des dossiers de configuration de WM (hypr, waybar, kitty…) ou des dotfiles à la racine du dépôt.",
        )
    if scripts:
        warnings.append(
            "Des scripts d'installation sont présents dans le dépôt (" + ", ".join(sorted(set(scripts)))
            + "). RiceHub ne les exécute jamais automatiquement."
        )
    if total_bytes > 200 * 1024 * 1024:
        warnings.append("Cette configuration est volumineuse (plus de 200 Mo) : l'application peut prendre un moment.")
    if total_files > 6000:
        warnings.append("Cette configuration contient plus de 6 000 fichiers : vérifie la liste avant d'appliquer.")
    if mode == "dotconfig" or mode == "config":
        root_label = "." if home_root == repo_root else home_root.relative_to(repo_root).as_posix()
    else:
        root_label = "." if home_root == repo_root else home_root.relative_to(repo_root).as_posix()

    return {
        "riceId": rice_id,
        "root": root_label,
        "mode": mode,
        "items": items,
        "fileCount": total_files,
        "totalBytes": total_bytes,
        "conflicts": total_conflicts,
        "warnings": warnings,
        "scripts": sorted(set(scripts)),
        "downloaded": True,
    }


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _backup_existing(dest: Path, home: Path, backup_home: Path, entries: list[dict[str, Any]]) -> None:
    rel = dest.relative_to(home).as_posix()
    backup_path = backup_home / rel
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink():
        target = os.readlink(dest)
        if backup_path.exists() or backup_path.is_symlink():
            _remove_path(backup_path)
        os.symlink(target, backup_path)
        entries.append({"path": rel, "existed": True, "type": "symlink", "linkTarget": target})
        dest.unlink()
    elif dest.is_dir():
        if backup_path.exists() or backup_path.is_symlink():
            _remove_path(backup_path)
        shutil.copytree(dest, backup_path, symlinks=True)
        entries.append({"path": rel, "existed": True, "type": "dir"})
        shutil.rmtree(dest)
    else:
        if backup_path.exists() or backup_path.is_symlink():
            _remove_path(backup_path)
        shutil.copy2(dest, backup_path)
        entries.append({"path": rel, "existed": True, "type": "file"})
        dest.unlink()


def _ensure_dir(
    path: Path,
    home: Path,
    backup_home: Path,
    entries: list[dict[str, Any]],
    touched: set[str],
    created_dirs: list[str],
) -> None:
    """Make sure *path* (and its parents under *home*) exists as a directory.

    Newly created directories are recorded so a restore can remove them again
    once they are empty. Existing files or symlinks in the way are backed up
    and replaced, exactly like conflicting files.
    """
    rel_path = path.relative_to(home)
    current = home
    for part in rel_path.parts:
        current = current / part
        rel = current.relative_to(home).as_posix()
        if current.is_symlink():
            if current.is_dir():
                # A symlinked directory (e.g. ~/.config -> dotfiles) is followed.
                continue
            if rel not in touched:
                _backup_existing(current, home, backup_home, entries)
                touched.add(rel)
            current.mkdir()
        elif current.exists() and not current.is_dir():
            if rel not in touched:
                _backup_existing(current, home, backup_home, entries)
                touched.add(rel)
            current.mkdir()
        elif not current.exists():
            current.mkdir()
            created_dirs.append(rel)


def _prune_created_dirs(home: Path, created_dirs: Any) -> None:
    """Remove directories created by an apply, deepest first, only when empty."""
    if not isinstance(created_dirs, list):
        return
    for rel in reversed(created_dirs):
        if not isinstance(rel, str) or not rel or rel.startswith("/") or ".." in PurePosixPath(rel).parts:
            continue
        path = home / rel
        try:
            if path.is_dir() and not path.is_symlink():
                path.rmdir()
        except OSError:
            # Not empty (the user added files) or already gone: leave it alone.
            pass


def _restore_entries(home: Path, backup_home: Path, entries: list[dict[str, Any]]) -> None:
    for entry in reversed(entries):
        rel = entry.get("path")
        if not isinstance(rel, str) or not rel or rel.startswith("/") or ".." in PurePosixPath(rel).parts:
            continue
        dest = home / rel
        backup_path = backup_home / rel
        if dest.exists() or dest.is_symlink():
            _remove_path(dest)
        if entry.get("existed"):
            dest.parent.mkdir(parents=True, exist_ok=True)
            if entry.get("type") == "symlink":
                target = entry.get("linkTarget") or (os.readlink(backup_path) if backup_path.is_symlink() else None)
                if target is None:
                    raise ManagerError("Sauvegarde de lien symbolique incomplète.")
                os.symlink(target, dest)
            elif entry.get("type") == "dir" or backup_path.is_dir():
                shutil.copytree(backup_path, dest, symlinks=True)
            else:
                shutil.copy2(backup_path, dest)


class RiceManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {"version": 1, "favorites": [], "downloads": {}, "applied": {}, "backups": []}
        self.reload()

    # -- state -----------------------------------------------------------------
    def reload(self) -> None:
        with self._lock:
            raw = config.load_json(config.state_path(), None)
            if not isinstance(raw, dict):
                raw = {}
            favorites = raw.get("favorites") if isinstance(raw.get("favorites"), list) else []
            self._state = {
                "version": 1,
                "favorites": [f for f in favorites if isinstance(f, str) and ID_RE.match(f)],
                "downloads": raw.get("downloads") if isinstance(raw.get("downloads"), dict) else {},
                "applied": raw.get("applied") if isinstance(raw.get("applied"), dict) else {},
                "backups": raw.get("backups") if isinstance(raw.get("backups"), list) else [],
            }

    def _save(self) -> None:
        config.atomic_write_json(config.state_path(), self._state)

    def public_state(self) -> dict[str, Any]:
        with self._lock:
            backups = sorted(
                [b for b in self._state["backups"] if isinstance(b, dict)],
                key=lambda b: str(b.get("createdAt") or ""),
                reverse=True,
            )
            return {
                "favorites": list(self._state["favorites"]),
                "downloads": {k: dict(v) for k, v in self._state["downloads"].items() if isinstance(v, dict)},
                "applied": {k: dict(v) for k, v in self._state["applied"].items() if isinstance(v, dict)},
                "backups": backups,
            }

    def toggle_favorite(self, rice_id: str, favorite: bool | None = None) -> dict[str, Any]:
        if not isinstance(rice_id, str) or not ID_RE.match(rice_id):
            raise ManagerError("Identifiant de rice invalide.")
        with self._lock:
            favorites: list[str] = self._state["favorites"]
            if favorite is None:
                favorite = rice_id not in favorites
            if favorite and rice_id not in favorites:
                favorites.append(rice_id)
            elif not favorite and rice_id in favorites:
                favorites.remove(rice_id)
            self._save()
            return self.public_state()

    def remove(self, rice_id: str) -> dict[str, Any]:
        """Delete a locally downloaded rice and forget its applied state.

        The downloaded folder is removed from RiceHub's data directory. Backups
        created by previous applies are kept so the user can still restore them.
        """
        if not isinstance(rice_id, str) or not ID_RE.match(rice_id) or rice_id in (".", ".."):
            raise ManagerError("Identifiant de rice invalide.")
        downloads_root = config.downloads_dir().resolve()
        with self._lock:
            had_download = rice_id in self._state["downloads"]
            had_applied = rice_id in self._state["applied"]
            if not had_download and not had_applied:
                raise ManagerError("Ce rice n'est pas installé localement.")
            self._state["downloads"].pop(rice_id, None)
            self._state["applied"].pop(rice_id, None)
            self._save()

        for candidate in (config.downloads_dir() / rice_id,):
            try:
                resolved = candidate.resolve()
            except OSError:
                continue
            if resolved == downloads_root or not resolved.is_relative_to(downloads_root):
                continue
            if resolved.is_dir() and not resolved.is_symlink():
                shutil.rmtree(resolved, ignore_errors=True)
            elif resolved.exists() or resolved.is_symlink():
                try:
                    resolved.unlink()
                except OSError:
                    pass
        return self.public_state()

    # -- snapshots -------------------------------------------------------------
    @staticmethod
    def snapshot(rice: dict[str, Any]) -> dict[str, Any]:
        keys = (
            "id", "wm", "author", "label", "title", "displayTitle", "description",
            "fallbackDescription", "repoUrl", "repoFullName", "imageUrl", "pageUrl",
            "configUrl", "stars", "pushedAt", "repoDescription",
        )
        return {key: rice.get(key) for key in keys if key in rice}

    # -- download --------------------------------------------------------------
    def download(self, rice: dict[str, Any], token: str | None = None, progress: ProgressCallback | None = None) -> dict[str, Any]:
        rice_id = rice.get("id", "")
        if not isinstance(rice_id, str) or not ID_RE.match(rice_id):
            raise ManagerError("Identifiant de rice invalide.")
        repo_url = rice.get("repoUrl")
        gh = parse_github_url(repo_url) if isinstance(repo_url, str) else None
        clone = clone_target(repo_url) if isinstance(repo_url, str) else None
        config_url = rice.get("configUrl")
        config_target = parse_github_url(config_url) if isinstance(config_url, str) else None
        use_config = bool(config_target and config_target.get("subdir"))
        if not use_config and gh is None and clone is None:
            raise ManagerError(
                "Ce rice n'a pas de configurations téléchargeables dans RiceHub-Data. "
                "Ouvre sa fiche ou sa galerie pour l'installer manuellement."
            )

        config.ensure_dirs()
        tmp = config.downloads_dir() / f".tmp-{rice_id[:40]}-{secrets.token_hex(4)}"
        repo_tmp = tmp / "repo"
        tmp.mkdir(parents=True, exist_ok=False)
        last_progress = [0.0]

        def emit(payload: dict[str, Any]) -> None:
            if not progress:
                return
            now = time.monotonic()
            if payload.get("phase") == "download":
                if now - last_progress[0] < 0.2:
                    return
                last_progress[0] = now
            try:
                progress(payload)
            except Exception:
                pass

        def on_bytes(received: int, total: int | None) -> None:
            emit({"phase": "download", "received": received, "total": total})

        try:
            emit({"phase": "prepare"})
            completed = False
            if use_config and config_target is not None:
                emit({"phase": "clone"})
                self._sparse_clone_subdir(config_target, repo_tmp, tmp)
                completed = True
            elif gh is not None:
                archive = tmp / "archive.zip"
                try:
                    self._download_github_zip(gh, archive, on_bytes)
                    emit({"phase": "extract"})
                    extract_dir = tmp / "extract"
                    self._extract_zip(archive, extract_dir)
                    self._use_subdir(extract_dir, clone.get("subdir") if clone else None, repo_tmp)
                    try:
                        archive.unlink()
                    except OSError:
                        pass
                    completed = True
                except (HttpError, NetworkError, zipfile.BadZipFile, ManagerError) as exc:
                    # A 404 from codeload means the repository is gone or private:
                    # cloning it would only produce a confusing authentication error.
                    if isinstance(exc, HttpError) and exc.status == 404:
                        raise ManagerError(self._friendly_download_error(exc)) from exc
                    # Fall back to a shallow git clone (useful when codeload is blocked).
                    if shutil.which("git") is None:
                        if isinstance(exc, ManagerError):
                            raise
                        raise ManagerError(self._friendly_download_error(exc)) from exc
                    shutil.rmtree(repo_tmp, ignore_errors=True)
                    self._git_clone(clone or clone_target(repo_url), repo_tmp, tmp, emit)
                    completed = True

            if not completed:
                self._git_clone(clone, repo_tmp, tmp, emit)

            if not repo_tmp.is_dir() or not any(repo_tmp.iterdir()):
                raise ManagerError("Le dépôt téléchargé est vide.")

            git_dir = repo_tmp / ".git"
            if git_dir.exists():
                shutil.rmtree(git_dir, ignore_errors=True)

            total_size = sum(
                f.stat().st_size for f in repo_tmp.rglob("*") if f.is_file() and not f.is_symlink()
            )
            meta = {
                "riceId": rice_id,
                "downloadedAt": config.now_iso(),
                "repoUrl": repo_url,
                "configUrl": config_url if use_config else None,
                "sizeBytes": total_size,
            }
            config.atomic_write_json(tmp / "download-meta.json", meta, mode=0o600)

            final_dir = config.downloads_dir() / rice_id
            if final_dir.exists():
                shutil.rmtree(final_dir)
            os.replace(tmp, final_dir)
            repo_dir = final_dir / "repo"

            entry = {
                "id": rice_id,
                "path": str(repo_dir),
                "downloadedAt": meta["downloadedAt"],
                "sizeBytes": total_size,
                "repoUrl": repo_url,
                "rice": self.snapshot(rice),
            }
            with self._lock:
                self._state["downloads"][rice_id] = entry
                self._save()
            emit({"phase": "done", "received": total_size, "total": total_size})
            return entry
        finally:
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def _friendly_download_error(exc: Exception) -> str:
        if isinstance(exc, HttpError):
            if exc.status == 404:
                return "Dépôt introuvable (404). Il a peut-être été supprimé ou rendu privé."
            return f"GitHub a refusé le téléchargement (HTTP {exc.status})."
        if isinstance(exc, zipfile.BadZipFile):
            return "L'archive téléchargée est corrompue ou n'est pas un dépôt valide."
        if isinstance(exc, NetworkError):
            return "Le téléchargement a échoué : " + str(exc)
        return str(exc) or "Le téléchargement a échoué."

    def _download_github_zip(self, gh: dict[str, Any], archive: Path, on_bytes: Callable[[int, int | None], None]) -> None:
        owner = gh["owner"]
        repo = gh["repo"]
        ref = gh.get("ref")
        client = GitHubClient(token=None, timeout=60.0)
        urls: list[str] = []
        if ref:
            urls.append(
                f"https://codeload.github.com/{owner}/{repo}/zip/{_quote_ref(ref)}"
            )
        urls.append(f"https://codeload.github.com/{owner}/{repo}/zip/HEAD")
        last_error: Exception | None = None
        for index, url in enumerate(urls):
            try:
                client.download(url, archive, progress=on_bytes, max_bytes=MAX_ARCHIVE_BYTES, timeout=60.0, api=False)
                if not zipfile.is_zipfile(archive):
                    raise ManagerError("L'archive reçue n'est pas un fichier ZIP valide.")
                return
            except (HttpError, NetworkError, ManagerError) as exc:
                last_error = exc
                try:
                    archive.unlink()
                except OSError:
                    pass
                if index == len(urls) - 1:
                    raise
        if last_error:
            raise last_error

    def _sparse_clone_subdir(self, target: dict[str, Any], repo_tmp: Path, tmp: Path) -> None:
        """Checkout only one sub-folder of a GitHub repository (partial clone).

        Used for the self-hosted configs stored in RiceHub-Data so downloading
        one rice never transfers the whole data repository.
        """
        git = shutil.which("git")
        if git is None:
            raise ManagerError(
                "Impossible de télécharger ce rice : Git est requis pour récupérer ses fichiers "
                "depuis le dépôt de données RiceHub."
            )
        owner, repo = target["owner"], target["repo"]
        subdir = target.get("subdir")
        ref = target.get("ref")
        if not subdir:
            raise ManagerError("Dossier de configurations introuvable dans le dépôt de données.")
        rel = PurePosixPath(subdir)
        if rel.is_absolute() or ".." in rel.parts:
            raise ManagerError("Dossier de configurations invalide.")
        clone_dir = tmp / "clone"
        if clone_dir.exists():
            shutil.rmtree(clone_dir, ignore_errors=True)
        git_url = f"https://github.com/{owner}/{repo}.git"
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env.setdefault("GIT_ASKPASS", "true")

        def run_git(args: list[str], timeout: float) -> None:
            try:
                proc = subprocess.run(
                    [git, *args],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=timeout,
                    env=env,
                    cwd=str(tmp),
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise ManagerError("Le téléchargement des configurations a dépassé le temps imparti.") from exc
            except OSError as exc:
                raise ManagerError("Impossible de lancer Git : " + str(exc)) from exc
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip().splitlines()
                text = detail[-1] if detail else "erreur inconnue"
                raise ManagerError(
                    "Impossible de récupérer les configurations de ce rice depuis le dépôt de données. "
                    "Détail : " + text[:200]
                )

        cmd = [
            "clone", "--depth", "1", "--filter=blob:none", "--no-checkout",
            "--single-branch", "--no-tags",
        ]
        if isinstance(ref, str) and ref and ref != "HEAD":
            cmd.extend(["--branch", ref])
        cmd.extend(["--", git_url, str(clone_dir)])
        run_git(cmd, 300)
        run_git(["-C", str(clone_dir), "sparse-checkout", "init", "--cone"], 30)
        run_git(["-C", str(clone_dir), "sparse-checkout", "set", rel.as_posix()], 60)
        run_git(["-C", str(clone_dir), "checkout"], 420)
        self._use_subdir(clone_dir, rel.as_posix(), repo_tmp)

    def _git_clone(self, target: dict[str, Any] | None, dest: Path, tmp: Path, emit: Callable[[dict[str, Any]], None]) -> None:
        if target is None:
            raise ManagerError("Lien de dépôt non compatible avec le téléchargement.")
        git = shutil.which("git")
        if git is None:
            raise ManagerError(
                "Impossible de télécharger ce dépôt : Git n'est pas installé et l'archive GitHub est indisponible."
            )
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        cmd = [git, "clone", "--depth", "1", "--single-branch", "--no-tags"]
        if target.get("ref"):
            cmd += ["--branch", str(target["ref"])]
        cmd += ["--", target["git_url"], str(dest)]
        emit({"phase": "clone"})
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env.setdefault("GIT_ASKPASS", "true")
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=240,
                env=env,
                cwd=str(tmp),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ManagerError("Le clonage Git a dépassé le temps imparti (4 minutes).") from exc
        except OSError as exc:
            raise ManagerError("Impossible de lancer Git : " + str(exc)) from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            detail_text = detail[-1] if detail else "erreur inconnue"
            raise ManagerError(
                "Le clonage du dépôt a échoué. Vérifie que le lien est public et accessible. Détail : " + detail_text[:200]
            )
        subdir = target.get("subdir")
        if subdir:
            extracted = tmp / "subdir-repo"
            self._use_subdir(dest, subdir, extracted)
            shutil.rmtree(dest, ignore_errors=True)
            os.replace(extracted, dest)

    def _use_subdir(self, base: Path, subdir: str | None, destination: Path) -> None:
        """Move *base* (or *base/subdir*) into *destination*."""
        source = base
        if subdir:
            rel = PurePosixPath(subdir)
            if rel.is_absolute() or ".." in rel.parts:
                raise ManagerError("Sous-dossier du dépôt invalide.")
            candidate = base.joinpath(*rel.parts)
            try:
                if not candidate.resolve().is_relative_to(base.resolve()):
                    raise ManagerError("Sous-dossier du dépôt invalide.")
            except OSError as exc:
                raise ManagerError("Sous-dossier du dépôt introuvable.") from exc
            if not candidate.is_dir():
                raise ManagerError(f"Sous-dossier « {subdir} » introuvable dans le dépôt.")
            source = candidate
        if destination.exists():
            shutil.rmtree(destination, ignore_errors=True)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(source, destination)
        except OSError:
            shutil.move(str(source), str(destination))

    def _extract_zip(self, archive: Path, dest: Path) -> None:
        dest.mkdir(parents=True, exist_ok=True)
        dest_resolved = dest.resolve()
        try:
            zf = zipfile.ZipFile(archive)
        except zipfile.BadZipFile as exc:
            raise ManagerError("L'archive téléchargée est corrompue.") from exc
        with zf:
            infos = zf.infolist()
            names = [info.filename for info in infos if info.filename]
            strip_first = False
            if names:
                tops = {PurePosixPath(name).parts[0] for name in names if PurePosixPath(name).parts}
                if len(tops) == 1:
                    top = next(iter(tops))
                    strip_first = all(len(PurePosixPath(n).parts) > 1 for n in names) or any(
                        info.is_dir() and PurePosixPath(info.filename).parts == (top,) for info in infos
                    )
            declared_total = 0
            file_count = 0
            for info in infos:
                raw_name = info.filename.replace("\\", "/")
                if not raw_name or raw_name.startswith("/"):
                    raise ManagerError("Archive refusée : chemin absolu détecté.")
                path = PurePosixPath(raw_name)
                if ".." in path.parts or (path.parts and ":" in path.parts[0]):
                    raise ManagerError("Archive refusée : tentative de sortie du dossier de téléchargement.")
                parts = path.parts[1:] if strip_first else path.parts
                parts = tuple(p for p in parts if p not in ("", "."))
                if not parts or parts[0] == "__MACOSX":
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    continue  # never extract symlinks from remote archives
                target = dest.joinpath(*parts)
                try:
                    if not target.resolve().is_relative_to(dest_resolved):
                        raise ManagerError("Archive refusée : chemin non sûr.")
                except OSError as exc:
                    raise ManagerError("Archive refusée : chemin non sûr.") from exc
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                file_count += 1
                if file_count > MAX_EXTRACT_FILES:
                    raise ManagerError("Archive refusée : trop de fichiers (limite 12 000).")
                declared_total += max(0, info.file_size)
                if declared_total > MAX_EXTRACT_BYTES:
                    raise ManagerError("Archive refusée : contenu décompressé trop volumineux (limite 500 Mo).")
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with zf.open(info, "r") as src, target.open("wb") as out:
                    while True:
                        chunk = src.read(262144)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_EXTRACT_BYTES:
                            raise ManagerError("Archive refusée : contenu décompressé trop volumineux.")
                        out.write(chunk)
                perm = (info.external_attr >> 16) & 0o777
                if perm & 0o111:
                    try:
                        target.chmod(0o755)
                    except OSError:
                        pass

    # -- plan / apply ----------------------------------------------------------
    def plan_for(self, rice: dict[str, Any], token: str | None = None, progress: ProgressCallback | None = None) -> dict[str, Any]:
        rice_id = rice.get("id", "")
        if not isinstance(rice_id, str) or not ID_RE.match(rice_id):
            raise ManagerError("Identifiant de rice invalide.")
        with self._lock:
            download = self._state["downloads"].get(rice_id)
        repo_dir: Path | None = None
        if isinstance(download, dict):
            candidate = Path(str(download.get("path") or ""))
            if candidate.is_dir() and any(candidate.iterdir()):
                repo_dir = candidate
        if repo_dir is None:
            entry = self.download(rice, token=token, progress=progress)
            repo_dir = Path(entry["path"])
        plan = build_plan(repo_dir, rice_id)
        plan["downloaded"] = True
        return plan

    def apply(self, rice: dict[str, Any], token: str | None = None, progress: ProgressCallback | None = None) -> dict[str, Any]:
        rice_id = rice.get("id", "")
        plan = self.plan_for(rice, token=token, progress=progress)
        if not plan["items"]:
            raise ManagerError(
                "Aucune configuration compatible n'a été détectée dans ce dépôt. "
                "Tu peux ouvrir le dossier téléchargé ou consulter les instructions du dépôt."
            )
        with self._lock:
            download = self._state["downloads"].get(rice_id)
        if not isinstance(download, dict):
            raise ManagerError("Le rice n'est pas téléchargé.")
        repo_root = Path(download["path"])
        home = config.target_home()
        home.mkdir(parents=True, exist_ok=True)
        backup_id = _now_backup_id()
        backup_dir = config.backups_dir() / backup_id
        backup_home = backup_dir / "home"
        backup_home.mkdir(parents=True, exist_ok=True)

        entries: list[dict[str, Any]] = []
        touched: set[str] = set()
        created_dirs: list[str] = []
        created = 0
        replaced = 0
        started = config.now_iso()
        try:
            for item in plan["items"]:
                source = repo_root / item["source"]
                dest_root = home / item["targetRel"]
                if item["kind"] == "file":
                    pairs = [(source, dest_root)]
                else:
                    files = _iter_source_files(source)
                    pairs = []
                    for file_path in files:
                        rel_inside = file_path.relative_to(source)
                        pairs.append((file_path, dest_root / rel_inside))
                for file_src, file_dest in pairs:
                    if file_src.is_symlink():
                        continue
                    rel = file_dest.relative_to(home).as_posix()
                    _ensure_dir(file_dest.parent, home, backup_home, entries, touched, created_dirs)
                    if file_dest.exists() or file_dest.is_symlink():
                        _backup_existing(file_dest, home, backup_home, entries)
                        replaced += 1
                    else:
                        entries.append({"path": rel, "existed": False, "type": None})
                        created += 1
                    shutil.copy2(file_src, file_dest)
        except Exception as exc:
            rollback_error: Exception | None = None
            try:
                _restore_entries(home, backup_home, entries)
                _prune_created_dirs(home, created_dirs)
            except Exception as rollback_exc:  # pragma: no cover - very rare
                rollback_error = rollback_exc
            if rollback_error is None:
                shutil.rmtree(backup_dir, ignore_errors=True)
                raise ManagerError(
                    "L'application a échoué et toutes les modifications ont été annulées. Détail : " + str(exc)
                ) from exc
            manifest = {
                "id": backup_id,
                "riceId": rice_id,
                "riceTitle": rice.get("displayTitle") or rice.get("title") or rice_id,
                "riceWm": rice.get("wm"),
                "createdAt": started,
                "status": "partial",
                "entries": entries,
                "createdDirs": created_dirs,
                "fileCount": len(entries),
                "errors": [str(exc), str(rollback_error)],
            }
            config.atomic_write_json(backup_dir / "manifest.json", manifest, mode=0o600)
            raise ManagerError(
                f"L'application a échoué et la restauration automatique est incomplète. "
                f"Une sauvegarde partielle se trouve dans {backup_dir}."
            ) from exc

        applied_at = config.now_iso()
        targets = [
            {"target": item["target"], "files": item["files"], "conflict": item["conflict"]}
            for item in plan["items"]
        ]
        manifest = {
            "id": backup_id,
            "riceId": rice_id,
            "riceTitle": rice.get("displayTitle") or rice.get("title") or rice_id,
            "riceWm": rice.get("wm"),
            "createdAt": started,
            "appliedAt": applied_at,
            "status": "active",
            "entries": entries,
            "createdDirs": created_dirs,
            "fileCount": len(entries),
            "targets": targets,
        }
        config.atomic_write_json(backup_dir / "manifest.json", manifest, mode=0o600)

        summary = {
            "id": backup_id,
            "riceId": rice_id,
            "riceTitle": manifest["riceTitle"],
            "riceWm": rice.get("wm"),
            "createdAt": started,
            "appliedAt": applied_at,
            "fileCount": len(entries),
            "replacedCount": replaced,
            "createdCount": created,
            "status": "active",
            "restoredAt": None,
            "targets": targets,
        }
        with self._lock:
            self._state["applied"][rice_id] = {
                "appliedAt": applied_at,
                "fileCount": len(entries),
                "backupId": backup_id,
                "root": plan["root"],
            }
            self._state["backups"] = [b for b in self._state["backups"] if isinstance(b, dict) and b.get("id") != backup_id]
            self._state["backups"].append(summary)
            self._prune_backups()
            self._save()
        return {
            "backupId": backup_id,
            "appliedAt": applied_at,
            "fileCount": len(entries),
            "replacedCount": replaced,
            "createdCount": created,
            "items": plan["items"],
            "warnings": plan["warnings"],
            "scripts": plan["scripts"],
            "root": plan["root"],
            "createdLinks": len([e for e in entries if e.get("type") == "symlink"]),
        }

    def _prune_backups(self) -> None:
        backups = [b for b in self._state["backups"] if isinstance(b, dict)]
        if len(backups) <= MAX_BACKUPS:
            return
        backups.sort(key=lambda b: str(b.get("createdAt") or ""))
        keep = backups[-MAX_BACKUPS:]
        removed = backups[:-MAX_BACKUPS]
        for item in removed:
            backup_id = str(item.get("id") or "")
            if BACKUP_ID_RE.match(backup_id):
                shutil.rmtree(config.backups_dir() / backup_id, ignore_errors=True)
        self._state["backups"] = keep

    # -- restore ---------------------------------------------------------------
    def restore_backup(self, backup_id: str) -> dict[str, Any]:
        if not isinstance(backup_id, str) or not BACKUP_ID_RE.match(backup_id) or ".." in backup_id:
            raise ManagerError("Identifiant de sauvegarde invalide.")
        backup_dir = config.backups_dir() / backup_id
        manifest_path = backup_dir / "manifest.json"
        manifest = config.load_json(manifest_path, None)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), list):
            raise ManagerError("Sauvegarde introuvable ou illisible.")
        if manifest.get("status") == "restored":
            raise ManagerError("Cette sauvegarde a déjà été restaurée.")
        if manifest.get("status") == "partial":
            raise ManagerError("Cette sauvegarde est partielle et ne peut pas être restaurée automatiquement.")
        entries = [e for e in manifest["entries"] if isinstance(e, dict)]
        home = config.target_home()
        home.mkdir(parents=True, exist_ok=True)
        try:
            _restore_entries(home, backup_dir / "home", entries)
            _prune_created_dirs(home, manifest.get("createdDirs"))
        except Exception as exc:
            raise ManagerError("La restauration a échoué : " + str(exc)) from exc

        restored_files = sum(1 for e in entries if e.get("existed"))
        removed_files = len(entries) - restored_files
        restored_at = config.now_iso()
        manifest["status"] = "restored"
        manifest["restoredAt"] = restored_at
        config.atomic_write_json(manifest_path, manifest, mode=0o600)
        rice_id = manifest.get("riceId")
        with self._lock:
            for item in self._state["backups"]:
                if isinstance(item, dict) and item.get("id") == backup_id:
                    item["status"] = "restored"
                    item["restoredAt"] = restored_at
            applied = self._state["applied"].get(rice_id) if isinstance(rice_id, str) else None
            if isinstance(applied, dict) and applied.get("backupId") == backup_id:
                self._state["applied"].pop(rice_id, None)
            self._save()
        return {
            "backupId": backup_id,
            "riceId": rice_id,
            "riceTitle": manifest.get("riceTitle"),
            "restoredAt": restored_at,
            "fileCount": len(entries),
            "restoredCount": restored_files,
            "removedCount": removed_files,
        }


def _quote_ref(ref: str) -> str:
    from urllib.parse import quote

    return quote(ref, safe="/")
