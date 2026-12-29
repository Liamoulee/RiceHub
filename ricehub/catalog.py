"""Fetch and parse the RiceHub catalogue hosted in an external GitHub repository.

The preferred layout (used by ``Liamoulee/RiceHub-Data``) stores every rice in
its own folder, grouped by window manager::

    rices.json                 lightweight index (one request on startup)
    <wm>/<rice>/rice.json      detailed metadata (source of truth)
    <wm>/<rice>/screenshot.webp
    <wm>/<rice>/configs/...    mirrored dotfiles

On startup/refresh RiceHub fetches only the root ``rices.json`` index, whose
entries carry the name, description, screenshot URL (``imageUrl``) and the
configs folder URL (``configUrl``). Dotfiles are downloaded only when the user
downloads or applies a rice (targeted sparse Git checkout).

When no ``rices.json`` exists, the app falls back to discovering the folders
through the GitHub tree API and reading each ``*/rice.json``; a README.md with
the historical ``<!-- RICES:START -->`` / ``<!-- RICES:END -->`` block is still
accepted as a last resort. No catalogue data is hardcoded in the app: every
entry comes from GitHub and is cached locally for offline use.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import threading
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath
from typing import Any

from . import config
from .github import GitHubClient, HttpError, NetworkError, parse_github_url

START_MARKER = "<!-- RICES:START -->"
END_MARKER = "<!-- RICES:END -->"
DATA_FILE = "rices.json"
README_FILE = "README.md"
RICE_FILE = "rice.json"
FOLDER_FILE = "*/rice.json"
FORMAT_JSON = "rices-json"
FORMAT_FOLDERS = "rice-folders"
FORMAT_README = "readme"
FOLDER_WORKERS = 8
META_TTL_SECONDS = 6 * 3600
META_WORKERS = 6
META_RESERVE = 2
_DATA_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class CatalogError(Exception):
    """A user-facing catalogue error (bad source, missing rices.json, offline…)."""


class _FileNotFound(Exception):
    """Internal signal: the requested catalogue file does not exist upstream."""


# ---------------------------------------------------------------------------
# Source validation
# ---------------------------------------------------------------------------
def parse_source(value: str) -> dict[str, str]:
    """Validate an ``owner/repo`` slug or a GitHub URL and normalize it."""
    raw = (value or "").strip()
    if not raw:
        raise CatalogError(f"Indique un dépôt GitHub, par exemple « {config.DEFAULT_SOURCE} ».")

    owner = repo = ""
    if "github.com" in raw.lower():
        parsed = parse_github_url(raw)
        if not parsed:
            raise CatalogError(
                "L'adresse GitHub est invalide. Utilise par exemple "
                f"« {config.DEFAULT_SOURCE} » ou « https://github.com/{config.DEFAULT_SOURCE} »."
            )
        owner, repo = parsed["owner"] or "", parsed["repo"] or ""
    else:
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?", raw)
        if not match:
            raise CatalogError(
                "Format de dépôt invalide. Utilise « propriétaire/dépôt », "
                f"par exemple « {config.DEFAULT_SOURCE} »."
            )
        owner, repo = match.group(1), match.group(2)

    if not owner or not repo or owner in (".", "..") or repo in (".", ".."):
        raise CatalogError("Le nom du dépôt GitHub est invalide.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        raise CatalogError("Le nom du dépôt GitHub contient des caractères non autorisés.")

    return {
        "owner": owner,
        "repo": repo,
        "full_name": f"{owner}/{repo}",
        "url": f"https://github.com/{owner}/{repo}",
    }


# ---------------------------------------------------------------------------
# README parsing
# ---------------------------------------------------------------------------
_ESCAPED_MD = re.compile(r"\\([!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _unescape_heading(text: str) -> str:
    return _WS_RE.sub(" ", _ESCAPED_MD.sub(r"\1", text)).strip()


def _strip_html(text: str) -> str:
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", text))).strip()


def _https_url(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    url = html.unescape(value).strip()
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return url


def _slugify(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_only).strip("-").lower()
    return slug[:52] or "rice"


def make_rice_id(wm: str, author: str, title: str, repo_url: str | None) -> str:
    slug = _slugify(f"{wm}-{title}")
    digest = hashlib.sha1(f"{wm}|{author}|{title}|{repo_url or ''}".encode("utf-8")).hexdigest()[:8]
    return f"{slug}-{digest}"


def display_title(wm: str, title: str) -> str:
    clean = _WS_RE.sub(" ", title or "").strip() or "Sans titre"
    if re.match(r"^\[[^\]]+\]", clean):
        return clean
    return f"[{wm}] {clean}" if wm else clean


def _extract_rice(wm: str, author_heading: str, lines: list[str]) -> dict[str, Any] | None:
    text = "\n".join(lines)
    author = _unescape_heading(author_heading)

    title_match = re.search(r"<b>(.*?)</b>", text, re.S)
    title = _strip_html(title_match.group(1)) if title_match else ""

    repo_match = re.search(r'<a\s+href="([^"]+)"[^>]*>\s*View repo\s*</a>', text, re.I | re.S)
    repo_url = _https_url(repo_match.group(1)) if repo_match else None

    img_match = re.search(r'<img\s+[^>]*src="([^"]+)"', text, re.I | re.S)
    image_url = _https_url(img_match.group(1)) if img_match else None

    page_url = None
    page_match = re.search(r'<a\s+href="([^"]+)"[^>]*>\s*<img\s', text, re.I | re.S)
    if page_match:
        candidate = _https_url(page_match.group(1))
        if candidate and candidate != image_url:
            page_url = candidate

    paragraphs = re.findall(r"<p>(.*?)</p>", text, re.S | re.I)
    desc_parts: list[str] = []
    fallback_description = False
    for paragraph in paragraphs:
        lower = paragraph.lower()
        if "<img" in lower:
            continue
        if "<b>" in lower and "view repo" in lower:
            continue
        if "view repo" in lower and "<b>" not in lower:
            continue
        stripped = paragraph.strip()
        if re.fullmatch(r"<i>.*?</i>", stripped, re.S | re.I):
            fallback_description = True
        clean = _strip_html(stripped)
        if clean:
            desc_parts.append(clean)
    description = _WS_RE.sub(" ", " ".join(desc_parts)).strip()

    if not title:
        title = author
    if not title:
        return None
    if not repo_url and not image_url:
        return None

    github = parse_github_url(repo_url) if repo_url else None
    repo_full_name = github["full_name"] if github else None

    return {
        "id": make_rice_id(wm, author, title, repo_url),
        "wm": wm,
        "author": author,
        "label": author,
        "title": title,
        "displayTitle": display_title(wm, title),
        "description": description,
        "fallbackDescription": fallback_description,
        "repoUrl": repo_url,
        "repoFullName": repo_full_name,
        "imageUrl": image_url,
        "pageUrl": page_url,
        "configUrl": None,
    }


def parse_readme(markdown: str) -> list[dict[str, Any]]:
    """Parse the RiceHub README format into a list of rice dictionaries."""
    if not isinstance(markdown, str) or not markdown.strip():
        raise CatalogError("Le README du dépôt est vide.")

    if START_MARKER in markdown and END_MARKER in markdown:
        start = markdown.index(START_MARKER) + len(START_MARKER)
        end = markdown.index(END_MARKER, start)
        block = markdown[start:end]
    else:
        block = markdown

    wm: str | None = None
    entries: list[tuple[str, str, list[str]]] = []
    current: tuple[str, str, list[str]] | None = None
    seen_marker = START_MARKER in markdown and END_MARKER in markdown

    for line in block.splitlines():
        if line.startswith("## "):
            heading = _unescape_heading(line[3:])
            if heading.lower() in ("contributing", "license", "contents"):
                wm = None
                current = None
                continue
            wm = heading
            current = None
        elif line.startswith("### "):
            if wm is not None:
                current = (wm, line[4:], [])
                entries.append(current)
        elif current is not None:
            current[2].append(line)

    rices: list[dict[str, Any]] = []
    for wm_name, author_heading, lines in entries:
        rice = _extract_rice(wm_name, author_heading, lines)
        if rice:
            rices.append(rice)

    if not rices:
        hint = "" if seen_marker else " (les marqueurs <!-- RICES:START --> / <!-- RICES:END --> sont recommandés)"
        raise CatalogError(
            "Aucun rice n'a été trouvé dans le README de ce dépôt. "
            "Vérifie qu'il utilise le format d'index RiceHub" + hint + "."
        )

    _ensure_unique_ids(rices)
    return rices


def _ensure_unique_ids(rices: list[dict[str, Any]]) -> None:
    """Guard against duplicate ids by salting collisions with the repo URL."""
    seen: set[str] = set()
    for rice in rices:
        base_id = rice["id"]
        if base_id in seen:
            salt = hashlib.sha1(f"{base_id}|{rice.get('repoUrl') or ''}".encode()).hexdigest()[:8]
            rice["id"] = f"{base_id}-{salt}"
            while rice["id"] in seen:
                salt = hashlib.sha1(salt.encode()).hexdigest()[:8]
                rice["id"] = f"{base_id}-{salt}"
        seen.add(rice["id"])


# ---------------------------------------------------------------------------
# rices.json parsing (preferred format for RiceHub-Data)
# ---------------------------------------------------------------------------
def _json_text(item: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = item.get(key)
        if isinstance(value, str):
            cleaned = _WS_RE.sub(" ", value).strip()
            if cleaned:
                return cleaned
    return ""


def _json_url(item: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = _https_url(item.get(key))
        if value:
            return value
    return None


def _normalize_data_rice(item: dict[str, Any]) -> dict[str, Any] | None:
    repo_url = _json_url(
        item, ("repoUrl", "repo_url", "sourceRepoUrl", "repository", "github", "githubUrl", "repo")
    )
    image_url = _json_url(item, ("imageUrl", "image_url", "screenshot", "thumbnail", "image"))
    page_url = _json_url(item, ("pageUrl", "page_url", "galleryUrl", "page"))
    config_url = _json_url(item, ("configUrl", "config_url"))
    if page_url == image_url:
        page_url = None
    if not repo_url and not image_url:
        return None

    wm = _json_text(item, ("wm", "windowManager", "window_manager")) or "Other"
    github = parse_github_url(repo_url) if repo_url else None
    repo_full_name = github["full_name"] if github else None
    author = _json_text(item, ("author", "creator", "auteur", "createdBy"))
    if not author:
        author = (github.get("owner") if github else None) or "Anonyme"
    title = _json_text(item, ("title", "name", "nom"))
    if not title:
        title = author
    description = _json_text(item, ("description", "desc", "summary"))
    fallback = item.get("fallbackDescription")
    fallback_description = fallback if isinstance(fallback, bool) else False

    explicit_id = item.get("id")
    if (
        isinstance(explicit_id, str)
        and _DATA_ID_RE.match(explicit_id.strip())
        and ".." not in explicit_id
    ):
        rice_id = explicit_id.strip()
    else:
        rice_id = make_rice_id(wm, author, title, repo_url)

    return {
        "id": rice_id,
        "wm": wm,
        "author": author,
        "label": author,
        "title": title,
        "displayTitle": display_title(wm, title),
        "description": description,
        "fallbackDescription": fallback_description,
        "repoUrl": repo_url,
        "repoFullName": repo_full_name,
        "imageUrl": image_url,
        "pageUrl": page_url,
        "configUrl": config_url,
    }


def parse_rices_data(raw: str) -> list[dict[str, Any]]:
    """Parse a RiceHub-Data ``rices.json`` document into rice dictionaries."""
    if not isinstance(raw, str) or not raw.strip():
        raise CatalogError("Le fichier rices.json du dépôt est vide.")
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise CatalogError("Le fichier rices.json du dépôt n'est pas un JSON valide.") from exc

    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict) and isinstance(payload.get("rices"), list):
        items = payload["rices"]
    elif isinstance(payload, dict) and isinstance(payload.get("items"), list):
        items = payload["items"]
    else:
        raise CatalogError(
            "Le fichier rices.json doit contenir un objet avec une liste « rices » "
            "(ou directement une liste de rices)."
        )

    rices: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        rice = _normalize_data_rice(item)
        if rice:
            rices.append(rice)

    if not rices:
        raise CatalogError(
            "Aucun rice valide trouvé dans rices.json. Vérifie que chaque entrée contient "
            "au moins un titre, un dépôt (repoUrl) ou une capture (imageUrl)."
        )
    _ensure_unique_ids(rices)
    return rices


# ---------------------------------------------------------------------------
# Folder catalogue (RiceHub-Data layout: <wm>/<rice>/rice.json + assets)
# ---------------------------------------------------------------------------
def _safe_relative_path(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or raw.startswith("/") or "\\" in raw:
        return None
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", raw):
        return None  # URL or scheme, not a relative path
    path = PurePosixPath(raw)
    if path.is_absolute() or ".." in path.parts:
        return None
    cleaned = path.as_posix()
    if cleaned in ("", "."):
        return None
    return cleaned


def _raw_file_url(src: dict[str, str], rel_path: str) -> str:
    owner = urllib.parse.quote(src["owner"])
    repo = urllib.parse.quote(src["repo"])
    encoded = urllib.parse.quote(rel_path, safe="/")
    return f"{GitHubClient.RAW}/{owner}/{repo}/HEAD/{encoded}"


def _normalize_folder_rice(
    item: dict[str, Any], folder: str, src: dict[str, str]
) -> dict[str, Any] | None:
    image_url: str | None = None
    for key in ("image", "imageUrl", "image_url", "screenshot", "thumbnail"):
        value = item.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        candidate = value.strip()
        if "://" in candidate or candidate.startswith("//"):
            image_url = _https_url(candidate)
        else:
            rel = _safe_relative_path(candidate)
            if rel:
                image_url = _raw_file_url(src, f"{folder}/{rel}")
        if image_url:
            break

    config_url: str | None = None
    for key in ("configUrl", "config_url"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            candidate = value.strip()
            if "://" in candidate or candidate.startswith("//"):
                config_url = _https_url(candidate)
            else:
                rel = _safe_relative_path(candidate)
                if rel:
                    config_url = (
                        f"https://github.com/{urllib.parse.quote(src['owner'])}/"
                        f"{urllib.parse.quote(src['repo'])}/tree/HEAD/"
                        f"{urllib.parse.quote(f'{folder}/{rel}', safe='/')}"
                    )
            if config_url:
                break

    if config_url is None:
        cfg_value = item.get("configs")
        if cfg_value is True:
            cfg_value = "configs"
        if isinstance(cfg_value, str) and cfg_value.strip():
            candidate = cfg_value.strip()
            if "://" in candidate or candidate.startswith("//"):
                config_url = _https_url(candidate)
            else:
                rel = _safe_relative_path(candidate)
                if rel:
                    config_url = (
                        f"https://github.com/{urllib.parse.quote(src['owner'])}/"
                        f"{urllib.parse.quote(src['repo'])}/tree/HEAD/"
                        f"{urllib.parse.quote(f'{folder}/{rel}', safe='/')}"
                    )

    pseudo = dict(item)
    pseudo["imageUrl"] = image_url
    pseudo["pageUrl"] = _json_url(item, ("pageUrl", "page_url", "galleryUrl", "page"))
    base = _normalize_data_rice(pseudo)
    if not base:
        return None
    base["configUrl"] = config_url
    return base


def parse_folders_data(raw: str, src: dict[str, str]) -> list[dict[str, Any]]:
    """Parse the bundled ``rice.json`` files fetched from a folder catalogue."""
    if not isinstance(raw, str) or not raw.strip():
        raise CatalogError("Le catalogue en dossiers du dépôt est vide.")
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise CatalogError("Le catalogue en dossiers du dépôt est illisible.") from exc
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, dict) or not files:
        raise CatalogError("Le catalogue en dossiers du dépôt ne contient aucun rice.json.")

    rices: list[dict[str, Any]] = []
    for path in sorted(files):
        if not isinstance(path, str) or not isinstance(files[path], str):
            continue
        parts = PurePosixPath(path).parts
        if len(parts) < 2 or parts[-1] != RICE_FILE:
            continue
        folder = "/".join(parts[:-1])
        if _safe_relative_path(folder) != folder:
            continue
        try:
            item = json.loads(files[path])
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        rice = _normalize_folder_rice(item, folder, src)
        if rice:
            rices.append(rice)

    if not rices:
        raise CatalogError(
            f"Aucun rice valide trouvé dans les dossiers de « {src.get('full_name', 'ce dépôt')} ». "
            "Chaque dossier de rice doit contenir un rice.json avec au moins un titre, "
            "un dépôt (repoUrl) ou une capture (image)."
        )
    _ensure_unique_ids(rices)
    return rices


# ---------------------------------------------------------------------------
# Service (cache + refresh + optional GitHub metadata)
# ---------------------------------------------------------------------------
def _empty_cache() -> dict[str, Any]:
    return {"version": 1, "sources": {}}


def _empty_meta() -> dict[str, Any]:
    return {"version": 1, "repos": {}}


class CatalogService:
    def __init__(self, cache_path: Path | None = None, meta_path: Path | None = None):
        self.cache_path = cache_path or config.catalog_cache_path()
        self.meta_path = meta_path or config.repo_meta_path()
        self._lock = threading.RLock()

    # -- persistence -----------------------------------------------------------
    def _load_cache(self) -> dict[str, Any]:
        data = config.load_json(self.cache_path, None)
        if not isinstance(data, dict) or not isinstance(data.get("sources"), dict):
            return _empty_cache()
        return data

    def _load_meta(self) -> dict[str, Any]:
        data = config.load_json(self.meta_path, None)
        if not isinstance(data, dict) or not isinstance(data.get("repos"), dict):
            return _empty_meta()
        return data

    # -- response building -----------------------------------------------------
    @staticmethod
    def _decorate(base_rices: list[dict[str, Any]], meta_repos: dict[str, Any]) -> list[dict[str, Any]]:
        decorated: list[dict[str, Any]] = []
        for base in base_rices:
            rice = dict(base)
            full = rice.get("repoFullName")
            meta = meta_repos.get(full) if full else None
            if isinstance(meta, dict) and not meta.get("missing"):
                rice["stars"] = meta.get("stars") if isinstance(meta.get("stars"), int) else None
                rice["pushedAt"] = meta.get("pushedAt") if isinstance(meta.get("pushedAt"), str) else None
                rice["repoDescription"] = meta.get("description") if isinstance(meta.get("description"), str) else None
            else:
                rice["stars"] = None
                rice["pushedAt"] = None
                rice["repoDescription"] = None
            decorated.append(rice)
        return decorated

    def _response(
        self,
        source: dict[str, str],
        entry: dict[str, Any],
        meta: dict[str, Any],
        *,
        from_cache: bool,
        offline: bool = False,
        error: str | None = None,
        warnings: list[str] | None = None,
        rate: dict[str, Any] | None = None,
        not_modified: bool = False,
        changed: bool = False,
    ) -> dict[str, Any]:
        meta_repos = meta.get("repos", {})
        base_rices = entry.get("rices") or []
        rices = self._decorate(base_rices, meta_repos)
        source_meta = meta_repos.get(source["full_name"])
        if not isinstance(source_meta, dict) or source_meta.get("missing"):
            source_meta = {}
        wms = {r["wm"] for r in rices if r.get("wm") and r.get("wm") != "Other"}
        meta_count = sum(1 for r in rices if r.get("stars") is not None or r.get("pushedAt") is not None)
        return {
            "rices": rices,
            "source": {
                "repo": source["full_name"],
                "url": source["url"],
                "description": source_meta.get("description") if isinstance(source_meta.get("description"), str) else None,
                "stars": source_meta.get("stars") if isinstance(source_meta.get("stars"), int) else None,
                "pushedAt": source_meta.get("pushedAt") if isinstance(source_meta.get("pushedAt"), str) else None,
                "count": len(rices),
                "wmCount": len(wms),
            },
            "fetchedAt": entry.get("fetchedAt"),
            "checkedAt": entry.get("checkedAt") or entry.get("fetchedAt"),
            "fromCache": from_cache,
            "offline": offline,
            "error": error,
            "warnings": warnings or [],
            "rateLimit": rate,
            "notModified": not_modified,
            "changed": changed,
            "metaCount": meta_count,
        }

    def cached(self, source: str) -> dict[str, Any] | None:
        """Return the cached catalogue for *source* without any network access."""
        try:
            src = parse_source(source)
        except CatalogError:
            return None
        with self._lock:
            cache = self._load_cache()
            meta = self._load_meta()
            entry = cache["sources"].get(src["full_name"])
            if not isinstance(entry, dict) or not isinstance(entry.get("rices"), list) or not entry.get("rices"):
                return None
            try:
                return self._response(src, entry, meta, from_cache=True)
            except Exception:
                return None

    # -- network ---------------------------------------------------------------
    @staticmethod
    def _entry_raw(entry: dict[str, Any] | None) -> str | None:
        if not isinstance(entry, dict):
            return None
        for key in ("raw", "readme"):
            value = entry.get(key)
            if isinstance(value, str):
                return value
        return None

    @classmethod
    def _entry_file(cls, entry: dict[str, Any] | None) -> str:
        if not isinstance(entry, dict):
            return ""
        value = entry.get("file")
        if isinstance(value, str) and value:
            return value
        return README_FILE if cls._entry_raw(entry) is not None else ""

    def _fetch_file(
        self,
        client: GitHubClient,
        src: dict[str, str],
        filename: str,
        entry: dict[str, Any] | None,
        force: bool,
    ) -> tuple[str, str | None, str, bool, list[str]]:
        warnings: list[str] = []
        owner, repo = src["owner"], src["repo"]
        same_file = self._entry_file(entry) == filename
        cached_raw = self._entry_raw(entry) if same_file else None
        cached_kind = (entry or {}).get("etag_kind") if same_file else None
        cached_etag = (entry or {}).get("etag") if same_file else None
        quoted_name = urllib.parse.quote(filename)

        if client.api_allowed(reserve=1):
            api_url = (
                f"{GitHubClient.API}/repos/{urllib.parse.quote(owner)}/"
                f"{urllib.parse.quote(repo)}/contents/{quoted_name}"
            )
            etag = cached_etag if (cached_kind == "api" and not force) else None
            try:
                response = client.get_text(
                    api_url,
                    accept="application/vnd.github.raw+json",
                    etag=etag,
                    api=True,
                    timeout=12.0,
                )
                if response.not_modified:
                    if cached_raw is not None:
                        return cached_raw, etag or response.etag, "api", False, warnings
                elif response.text is not None:
                    return response.text, response.etag, "api", True, warnings
            except HttpError as exc:
                if exc.status == 404:
                    raise _FileNotFound(filename) from exc
                if exc.status == 401:
                    warnings.append("Jeton GitHub invalide : lecture publique utilisée à la place.")
                elif exc.status in (403, 429):
                    if not client.token:
                        warnings.append("Limite de l'API GitHub atteinte : lecture via raw.githubusercontent.com.")
                # Other API failures fall back to raw.githubusercontent.com.
            except NetworkError as exc:
                raise CatalogError(
                    "Impossible de joindre GitHub. Vérifie ta connexion Internet puis réessaie."
                ) from exc

        raw_url = (
            f"{GitHubClient.RAW}/{urllib.parse.quote(owner)}/"
            f"{urllib.parse.quote(repo)}/HEAD/{quoted_name}"
        )
        etag = cached_etag if (cached_kind == "raw" and not force) else None
        try:
            response = client.get_text(raw_url, accept="text/plain", etag=etag, api=False, timeout=12.0)
            if response.not_modified and cached_raw is not None:
                return cached_raw, etag or response.etag, "raw", False, warnings
            if response.text is not None:
                return response.text, response.etag, "raw", True, warnings
            raise CatalogError("Réponse vide reçue depuis GitHub.")
        except HttpError as exc:
            if exc.status == 404:
                raise _FileNotFound(filename) from exc
            raise CatalogError(f"GitHub a refusé la requête (HTTP {exc.status}). Réessaie plus tard.") from exc
        except NetworkError as exc:
            raise CatalogError(
                "Impossible de joindre GitHub. Vérifie ta connexion Internet puis réessaie."
            ) from exc

    def _fetch_folders(
        self,
        client: GitHubClient,
        src: dict[str, str],
        entry: dict[str, Any] | None,
        force: bool,
    ) -> tuple[str, str | None, str, bool, list[str], str, str]:
        """Fetch the folder catalogue through the GitHub tree API + raw files."""
        warnings: list[str] = []
        same_file = (
            isinstance(entry, dict)
            and entry.get("format") == FORMAT_FOLDERS
            and self._entry_file(entry) == FOLDER_FILE
        )
        cached_raw = self._entry_raw(entry) if same_file else None
        cached_kind = (entry or {}).get("etag_kind") if same_file else None
        cached_etag = (entry or {}).get("etag") if same_file else None
        owner = urllib.parse.quote(src["owner"])
        repo = urllib.parse.quote(src["repo"])
        api_url = (
            f"{GitHubClient.API}/repos/{owner}/{repo}/git/trees/HEAD?recursive=1"
        )
        etag = cached_etag if (cached_kind == "api" and not force) else None
        try:
            response = client.get_json(api_url, etag=etag, timeout=12.0)
        except HttpError as exc:
            if exc.status in (403, 429) and isinstance(entry, dict) and entry.get("format") == FORMAT_FOLDERS:
                raise CatalogError(
                    "Limite de l'API GitHub atteinte : impossible de lister les dossiers du catalogue. "
                    "Réessaie plus tard ou ajoute un jeton GitHub dans les paramètres."
                ) from exc
            if exc.status in (404, 409):
                raise _FileNotFound(FOLDER_FILE) from exc
            # Rate limit / transient API failure: let the README legacy
            # fallback (raw.githubusercontent.com) have a chance.
            raise _FileNotFound(FOLDER_FILE) from exc
        except NetworkError as exc:
            if "taille maximale" in str(exc):
                raise CatalogError(
                    "Le catalogue en dossiers de ce dépôt est trop volumineux pour l'API GitHub. "
                    "Ajoute un index rices.json à sa racine (voir scripts/build_index.py de RiceHub-Data)."
                ) from exc
            raise CatalogError(
                "Impossible de joindre GitHub. Vérifie ta connexion Internet puis réessaie."
            ) from exc

        if response.not_modified:
            if cached_raw is not None:
                return cached_raw, etag or response.etag, "api", False, warnings, FORMAT_FOLDERS, FOLDER_FILE
            # Cache entry was unusable: retry once without ETag.
            try:
                response = client.get_json(api_url, etag=None, timeout=12.0)
            except (HttpError, NetworkError) as exc:
                raise CatalogError("Impossible de récupérer le catalogue GitHub.") from exc

        data = response.data
        if not isinstance(data, dict):
            raise CatalogError("Réponse invalide reçue de l'API GitHub pour le catalogue.")
        tree = data.get("tree")
        if not isinstance(tree, list):
            raise CatalogError("Réponse invalide reçue de l'API GitHub pour le catalogue.")
        if data.get("truncated"):
            warnings.append(
                "L'arborescence du dépôt est tronquée par GitHub : certains rices peuvent manquer."
            )

        paths: list[str] = []
        for item in tree:
            if not isinstance(item, dict) or item.get("type") != "blob":
                continue
            path = item.get("path")
            if not isinstance(path, str):
                continue
            parts = PurePosixPath(path).parts
            if len(parts) < 2 or parts[-1] != RICE_FILE:
                continue
            if _safe_relative_path(path) == path:
                paths.append(path)
        paths = sorted(set(paths))
        if not paths:
            raise _FileNotFound(FOLDER_FILE)

        files: dict[str, str] = {}

        def fetch_one(path: str) -> None:
            url = _raw_file_url(src, path)
            try:
                res = client.get_text(url, accept="text/plain", api=False, timeout=12.0)
            except HttpError as exc:
                if exc.status == 404:
                    return
                warnings.append(f"Le fichier {path} n'a pas pu être lu (HTTP {exc.status}).")
                return
            except NetworkError as exc:
                raise CatalogError(
                    "Impossible de joindre GitHub. Vérifie ta connexion Internet puis réessaie."
                ) from exc
            if res.text is not None:
                files[path] = res.text

        workers = max(1, min(FOLDER_WORKERS, len(paths)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ricehub-rices") as pool:
            futures = [pool.submit(fetch_one, path) for path in paths]
            for future in as_completed(futures):
                future.result()

        if not files:
            raise _FileNotFound(FOLDER_FILE)
        if len(files) < len(paths):
            warnings.append(
                f"{len(paths) - len(files)} fichier(s) rice.json n'ont pas pu être chargés."
            )

        bundle = json.dumps(
            {"tree": data.get("sha"), "files": files},
            ensure_ascii=False,
            sort_keys=True,
        )
        return bundle, response.etag, "api", True, warnings, FORMAT_FOLDERS, FOLDER_FILE

    def _fetch_document(
        self,
        client: GitHubClient,
        src: dict[str, str],
        entry: dict[str, Any] | None,
        force: bool,
    ) -> tuple[str, str | None, str, bool, list[str], str, str]:
        """Fetch rices.json (lightweight index), then folders, then README.md.

        ``rices.json`` is always tried first so a single conditional request
        loads the whole catalogue on startup and refreshes.
        """
        warnings: list[str] = []
        for kind in ("json", "folders", "readme"):
            try:
                if kind == "json":
                    raw, etag, etag_kind, fetched_new, file_warnings = self._fetch_file(
                        client, src, DATA_FILE, entry, force
                    )
                    fmt, filename = FORMAT_JSON, DATA_FILE
                elif kind == "folders":
                    raw, etag, etag_kind, fetched_new, file_warnings, fmt, filename = self._fetch_folders(
                        client, src, entry, force
                    )
                else:
                    raw, etag, etag_kind, fetched_new, file_warnings = self._fetch_file(
                        client, src, README_FILE, entry, force
                    )
                    fmt, filename = FORMAT_README, README_FILE
            except _FileNotFound:
                continue
            warnings.extend(file_warnings)
            return raw, etag, etag_kind, fetched_new, warnings, fmt, filename
        raise CatalogError(
            f"Aucun catalogue trouvé dans « {src['full_name']} » : ni dossiers <wm>/<rice>/{RICE_FILE}, "
            f"ni {DATA_FILE} ni {README_FILE}. Vérifie que le dépôt existe, qu'il est public "
            f"et qu'il contient des dossiers de rices au format RiceHub-Data."
        )

    def _enrich_meta(self, client: GitHubClient, wanted: list[str], meta: dict[str, Any]) -> list[str]:
        """Fetch stars / last push dates from GitHub's REST API, best effort."""
        warnings: list[str] = []
        repos = meta.setdefault("repos", {})
        pending_etag: list[str] = []
        pending_new: list[str] = []

        for full in wanted:
            entry = repos.get(full)
            fresh = False
            if isinstance(entry, dict):
                age = config.age_seconds(entry.get("checkedAt") or entry.get("fetchedAt"))
                fresh = age is not None and age < META_TTL_SECONDS
            if fresh:
                continue
            if isinstance(entry, dict) and entry.get("etag"):
                pending_etag.append(full)
            else:
                pending_new.append(full)

        # Conditional requests against entries we already know are free when
        # GitHub answers 304, so try those first.
        ordered = pending_etag + pending_new
        if not ordered:
            return warnings

        stop_event = threading.Event()
        skipped_for_rate = False
        network_failed = False
        results: list[tuple[str, str, dict[str, Any] | None, str | None]] = []

        def fetch(full: str) -> tuple[str, str, dict[str, Any] | None, str | None]:
            nonlocal skipped_for_rate, network_failed
            if stop_event.is_set() or not client.api_allowed(reserve=META_RESERVE):
                skipped_for_rate = True
                return full, "skipped", None, None
            entry = repos.get(full) if isinstance(repos.get(full), dict) else None
            etag = entry.get("etag") if entry else None
            try:
                res = client.get_json(
                    f"{GitHubClient.API}/repos/{urllib.parse.quote(full, safe='/')}",
                    etag=etag,
                    timeout=6.0,
                )
                if res.not_modified:
                    return full, "not_modified", None, None
                return full, "ok", res.data or {}, res.etag
            except HttpError as exc:
                if exc.status == 404:
                    return full, "missing", None, None
                if exc.status in (403, 429):
                    skipped_for_rate = True
                    stop_event.set()
                    return full, "skipped", None, None
                return full, "error", None, str(exc)
            except NetworkError as exc:
                network_failed = True
                stop_event.set()
                return full, "error", None, str(exc)

        workers = max(1, min(META_WORKERS, len(ordered)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ricehub-meta") as pool:
            futures = [pool.submit(fetch, full) for full in ordered]
            for future in as_completed(futures):
                try:
                    results.append(future.result())
                except Exception:  # pragma: no cover - defensive, fetch() catches
                    continue

        now = config.now_iso()
        for full, status, data, etag in results:
            if status == "ok" and data is not None:
                repos[full] = {
                    "etag": etag,
                    "stars": data.get("stargazers_count") if isinstance(data.get("stargazers_count"), int) else None,
                    "pushedAt": data.get("pushed_at") if isinstance(data.get("pushed_at"), str) else None,
                    "description": (str(data.get("description"))[:400] if data.get("description") else None),
                    "htmlUrl": data.get("html_url") if isinstance(data.get("html_url"), str) else None,
                    "archived": bool(data.get("archived")),
                    "fetchedAt": now,
                    "checkedAt": now,
                    "missing": False,
                }
            elif status == "not_modified":
                entry = repos.get(full)
                if isinstance(entry, dict):
                    entry["checkedAt"] = now
                    entry["fetchedAt"] = entry.get("fetchedAt") or now
            elif status == "missing":
                repos[full] = {
                    "etag": None,
                    "stars": None,
                    "pushedAt": None,
                    "description": None,
                    "htmlUrl": None,
                    "fetchedAt": now,
                    "checkedAt": now,
                    "missing": True,
                }

        if network_failed and not client.token:
            warnings.append(
                "Les étoiles et dates GitHub n'ont pas pu être actualisées (réseau ou limite API). "
                "Le catalogue reste disponible."
            )
        elif skipped_for_rate and not client.token:
            warnings.append(
                "Certaines étoiles et dates GitHub n'ont pas été actualisées : limite de l'API atteinte. "
                "Ajoute un jeton GitHub dans les paramètres pour l'éviter."
            )
        return warnings

    def refresh(self, source: str, token: str | None = None, force: bool = False) -> dict[str, Any]:
        """Fetch the catalogue from GitHub, falling back to the local cache offline."""
        src = parse_source(source)
        full = src["full_name"]
        with self._lock:
            cache = self._load_cache()
            meta = self._load_meta()
            entry = cache["sources"].get(full)
            if not isinstance(entry, dict):
                entry = None

            client = GitHubClient(token=token, timeout=12.0)
            warnings: list[str] = []
            try:
                raw, etag, etag_kind, fetched_new, fetch_warnings, fmt, filename = self._fetch_document(
                    client, src, entry, force
                )
                warnings.extend(fetch_warnings)
            except CatalogError as exc:
                if entry is not None and isinstance(entry.get("rices"), list) and entry.get("rices"):
                    cached_response = self._response(
                        src, entry, meta, from_cache=True, offline=True, error=str(exc), rate=client.rate_snapshot()
                    )
                    return cached_response
                raise

            now = config.now_iso()
            changed = False
            if fetched_new or entry is None or self._entry_file(entry) != filename:
                if fmt == FORMAT_JSON:
                    base_rices = parse_rices_data(raw)
                elif fmt == FORMAT_FOLDERS:
                    base_rices = parse_folders_data(raw, src)
                else:
                    base_rices = parse_readme(raw)
                previous = cache["sources"].get(full)
                if (
                    not isinstance(previous, dict)
                    or self._entry_raw(previous) != raw
                    or previous.get("format") != fmt
                ):
                    changed = True
                entry = {
                    "source": full,
                    "raw": raw,
                    "format": fmt,
                    "file": filename,
                    "etag": etag,
                    "etag_kind": etag_kind,
                    "fetchedAt": now,
                    "checkedAt": now,
                    "rices": base_rices,
                }
                cache["sources"][full] = entry
            else:
                entry["checkedAt"] = now
                if etag:
                    entry["etag"] = etag
                entry["format"] = fmt
                entry["file"] = filename
                cache["sources"][full] = entry

            base_rices = entry.get("rices") or []
            wanted: list[str] = []
            for base in base_rices:
                repo_full = base.get("repoFullName")
                if isinstance(repo_full, str) and repo_full and repo_full not in wanted:
                    wanted.append(repo_full)
            # Lightweight index entries have no repoUrl/repoFullName: skip the
            # per-repository GitHub API calls entirely (one request on startup).
            if wanted and full not in wanted:
                wanted.append(full)

            if wanted:
                try:
                    warnings.extend(self._enrich_meta(client, wanted, meta))
                except Exception:  # metadata must never break the catalogue
                    warnings.append("Métadonnées GitHub indisponibles : le catalogue est affiché sans les étoiles.")

            # Persist only after everything succeeded so a crash cannot corrupt the cache.
            config.atomic_write_json(self.meta_path, meta)
            config.atomic_write_json(self.cache_path, cache)

            response = self._response(
                src,
                entry,
                meta,
                from_cache=False,
                warnings=warnings,
                rate=client.rate_snapshot(),
                not_modified=not fetched_new,
                changed=changed,
            )
            return response
