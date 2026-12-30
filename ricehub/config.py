"""Paths, JSON persistence helpers and constants for RiceHub."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP_NAME = "RiceHub"
from . import __version__ as APP_VERSION
DEFAULT_SOURCE = "Liamoulee/RiceHub-Data"
PROJECT_DIR = Path(__file__).resolve().parent.parent
UI_DIR = PROJECT_DIR / "ui"
ASSETS_DIR = PROJECT_DIR / "assets"


def _xdg(env_var: str, default_rel: str, *parts: str) -> Path:
    base = os.environ.get(env_var)
    if base:
        return Path(base).expanduser().joinpath(*parts)
    return Path.home().joinpath(default_rel, *parts)


def data_dir() -> Path:
    override = os.environ.get("RICEHUB_DATA_DIR")
    if override:
        return Path(override).expanduser()
    return _xdg("XDG_DATA_HOME", ".local/share", "ricehub")


def config_dir() -> Path:
    override = os.environ.get("RICEHUB_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    return _xdg("XDG_CONFIG_HOME", ".config", "ricehub")


def cache_dir() -> Path:
    override = os.environ.get("RICEHUB_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    return _xdg("XDG_CACHE_HOME", ".cache", "ricehub")


def target_home() -> Path:
    """Directory where rices are applied.

    Defaults to the real user home. RICEHUB_TARGET_HOME exists for tests and
    dry runs so nothing ever touches a real home by accident.
    """
    override = os.environ.get("RICEHUB_TARGET_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home()


def settings_path() -> Path:
    return config_dir() / "settings.json"


def state_path() -> Path:
    return data_dir() / "state.json"


def downloads_dir() -> Path:
    return data_dir() / "downloads"


def backups_dir() -> Path:
    return data_dir() / "backups"


def catalog_cache_path() -> Path:
    return cache_dir() / "catalog_cache.json"


def repo_meta_path() -> Path:
    return cache_dir() / "repo_meta.json"


def ensure_dirs() -> None:
    for path in (data_dir(), config_dir(), cache_dir(), downloads_dir(), backups_dir()):
        path.mkdir(parents=True, exist_ok=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def age_seconds(value: Any) -> float | None:
    dt = parse_iso(value)
    if dt is None:
        return None
    return (datetime.now(timezone.utc) - dt).total_seconds()


def load_json(path: Path, default: Any) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        return default


def atomic_write_json(path: Path, data: Any, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
