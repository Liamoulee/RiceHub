"""RiceHub — a Linux rice manager backed by a GitHub index."""

from pathlib import Path

_FALLBACK_VERSION = "0.4"


def _load_version() -> str:
    """Read the version from the ``VERSION`` file at the repo root.

    The file is re-read on every import, so an updated file is picked up
    at the next start. ``RICEHUB_VERSION`` overrides the file (used to
    freeze a version or to test).
    """
    import os

    override = os.environ.get("RICEHUB_VERSION")
    if override and override.strip():
        return override.strip()
    here = Path(__file__).resolve()
    for candidate in (here.parent.parent / "VERSION", here.parent / "VERSION", Path.cwd() / "VERSION"):
        try:
            if candidate.is_file():
                value = candidate.read_text(encoding="utf-8").strip()
                if value:
                    return value
        except OSError:
            continue
    return _FALLBACK_VERSION


__version__ = _load_version()
__app_id__ = "io.github.ricehub.RiceHub"
