"""Small, dependency-free GitHub/HTTP client used by RiceHub."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import __version__

USER_AGENT = f"RiceHub/{__version__} (+https://github.com/Liamoulee/RiceHub)"


class NetworkError(Exception):
    """The network request could not be completed."""


class HttpError(Exception):
    def __init__(self, status: int, message: str = "", headers: Any = None, url: str = ""):
        super().__init__(message or f"HTTP {status}")
        self.status = status
        self.message = message
        self.headers = headers
        self.url = url


@dataclass
class TextResponse:
    text: str | None
    etag: str | None
    not_modified: bool


@dataclass
class JsonResponse:
    data: dict[str, Any] | None
    etag: str | None
    not_modified: bool


def _header(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    try:
        value = headers.get(name)
    except AttributeError:
        return None
    return str(value) if value is not None else None


def _read_limited(response: Any, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise NetworkError("La réponse dépasse la taille maximale autorisée.")
        chunks.append(chunk)
    return b"".join(chunks)


class GitHubClient:
    """Wraps the few GitHub endpoints RiceHub needs.

    Requests are designed to be conditional (ETag) so refreshes stay cheap and
    respect GitHub's unauthenticated rate limit.
    """

    API = "https://api.github.com"
    RAW = "https://raw.githubusercontent.com"

    def __init__(self, token: str | None = None, timeout: float = 15.0):
        self.token = (token or "").strip()
        self.timeout = timeout
        self.rate_limit: int | None = None
        self.rate_remaining: int | None = None
        self.rate_reset: int | None = None
        self._rate_lock = threading.Lock()
        self._opener = urllib.request.build_opener()

    # -- rate limit bookkeeping ------------------------------------------------
    def _update_rate(self, headers: Any) -> None:
        remaining = _header(headers, "x-ratelimit-remaining")
        limit = _header(headers, "x-ratelimit-limit")
        reset = _header(headers, "x-ratelimit-reset")
        with self._rate_lock:
            try:
                if remaining is not None:
                    self.rate_remaining = int(remaining)
                if limit is not None:
                    self.rate_limit = int(limit)
                if reset is not None:
                    self.rate_reset = int(reset)
            except ValueError:
                pass

    def api_allowed(self, reserve: int = 0) -> bool:
        if self.token:
            return True
        with self._rate_lock:
            if self.rate_remaining is None:
                return True
            return self.rate_remaining > reserve

    def rate_snapshot(self) -> dict[str, Any]:
        with self._rate_lock:
            return {
                "limit": self.rate_limit,
                "remaining": self.rate_remaining,
                "reset": self.rate_reset,
                "authenticated": bool(self.token),
            }

    # -- low level -------------------------------------------------------------
    def _headers(self, accept: str | None = None, etag: str | None = None, api: bool = True) -> dict[str, str]:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": accept or ("application/vnd.github+json" if api else "*/*"),
        }
        if api:
            headers["X-GitHub-Api-Version"] = "2022-11-28"
        if self.token and api:
            headers["Authorization"] = f"Bearer {self.token}"
        if etag:
            headers["If-None-Match"] = etag
        return headers

    def _open(self, url: str, *, headers: dict[str, str], timeout: float | None = None, api: bool = True) -> Any:
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            response = self._opener.open(request, timeout=timeout or self.timeout)
            if api:
                self._update_rate(response.headers)
            return response
        except urllib.error.HTTPError as exc:
            if api:
                self._update_rate(exc.headers)
            if exc.code == 304:
                raise
            body = ""
            try:
                body = exc.read(2048).decode("utf-8", "replace")
            except Exception:
                pass
            message = ""
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    message = str(parsed.get("message") or "")
            except ValueError:
                message = body.strip()[:200]
            raise HttpError(exc.code, message, exc.headers, url) from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise NetworkError(f"Impossible de joindre GitHub ({reason}).") from exc

    def get_text(
        self,
        url: str,
        *,
        accept: str | None = None,
        etag: str | None = None,
        api: bool = True,
        timeout: float | None = None,
        max_bytes: int = 8 * 1024 * 1024,
    ) -> TextResponse:
        headers = self._headers(accept=accept, etag=etag, api=api)
        try:
            with self._open(url, headers=headers, timeout=timeout, api=api) as response:
                raw = _read_limited(response, max_bytes)
                encoding = response.headers.get_content_charset() or "utf-8"
                return TextResponse(
                    text=raw.decode(encoding, "replace"),
                    etag=_header(response.headers, "etag"),
                    not_modified=False,
                )
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return TextResponse(text=None, etag=etag, not_modified=True)
            raise

    def get_json(
        self,
        url: str,
        *,
        etag: str | None = None,
        timeout: float | None = None,
    ) -> JsonResponse:
        headers = self._headers(accept="application/vnd.github+json", etag=etag, api=True)
        try:
            with self._open(url, headers=headers, timeout=timeout, api=True) as response:
                raw = _read_limited(response, 4 * 1024 * 1024)
                try:
                    data = json.loads(raw.decode("utf-8", "replace"))
                except ValueError as exc:
                    raise NetworkError("Réponse JSON invalide reçue depuis GitHub.") from exc
                return JsonResponse(
                    data=data if isinstance(data, dict) else None,
                    etag=_header(response.headers, "etag"),
                    not_modified=False,
                )
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return JsonResponse(data=None, etag=etag, not_modified=True)
            raise

    def download(
        self,
        url: str,
        destination: Path,
        *,
        progress: Callable[[int, int | None], None] | None = None,
        max_bytes: int = 400 * 1024 * 1024,
        timeout: float = 60.0,
        api: bool = False,
    ) -> tuple[int, str | None]:
        """Stream a URL to *destination*. Returns (bytes written, content type)."""
        headers = self._headers(accept="application/octet-stream" if not api else "application/vnd.github+json", api=api)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._open(url, headers=headers, timeout=timeout, api=api) as response:
                length_header = _header(response.headers, "content-length")
                try:
                    total = int(length_header) if length_header else None
                except ValueError:
                    total = None
                if total is not None and total > max_bytes:
                    raise NetworkError("L'archive est trop volumineuse pour être téléchargée.")
                content_type = _header(response.headers, "content-type")
                written = 0
                with destination.open("wb") as handle:
                    while True:
                        chunk = response.read(131072)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > max_bytes:
                            raise NetworkError("L'archive dépasse la taille maximale autorisée (400 Mo).")
                        handle.write(chunk)
                        if progress:
                            progress(written, total)
                return written, content_type
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise
            raise


def parse_github_url(url: str) -> dict[str, str | None] | None:
    """Extract owner/repo/ref/subdir from a GitHub repository URL.

    Returns None for URLs that do not point at a GitHub repository (for
    instance a plain website) or for non-GitHub hosts.
    """
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if host not in ("github.com", "www.github.com"):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not owner or not repo:
        return None
    ref: str | None = None
    subdir: str | None = None
    if len(parts) >= 4 and parts[2] in ("tree", "blob"):
        ref = urllib.parse.unquote(parts[3])
        if len(parts) > 4 and parts[2] == "tree":
            subdir = "/".join(urllib.parse.unquote(p) for p in parts[4:])
    return {
        "host": "github.com",
        "owner": owner,
        "repo": repo,
        "ref": ref,
        "subdir": subdir,
        "full_name": f"{owner}/{repo}",
        "canonical": f"https://github.com/{owner}/{repo}",
    }


def clone_target(url: str) -> dict[str, str] | None:
    """Return a normalized https git URL and optional ref/subdir for clone fallback."""
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if host not in ("github.com", "www.github.com", "codeberg.org", "gitlab.com", "git.sr.ht", "sr.ht"):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return None
    owner = parts[0]
    repo = parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    ref: str | None = None
    subdir: str | None = None
    # Only GitHub tree URLs are unambiguous enough to extract a branch and
    # sub-folder; other forges are cloned from their default branch.
    if host in ("github.com", "www.github.com") and len(parts) >= 4 and parts[2] in ("tree", "blob"):
        ref = urllib.parse.unquote(parts[3])
        if len(parts) > 4 and parts[2] == "tree":
            subdir = "/".join(urllib.parse.unquote(p) for p in parts[4:])
    clean_host = "github.com" if host == "www.github.com" else host
    return {
        "host": clean_host,
        "owner": owner,
        "repo": repo,
        "ref": ref,
        "subdir": subdir,
        "full_name": f"{owner}/{repo}",
        "git_url": f"https://{clean_host}/{owner}/{repo}.git",
        "canonical": f"https://{clean_host}/{owner}/{repo}",
    }


def throttle(seconds: float) -> Callable[[Callable[..., None]], Callable[..., None]]:
    """Decorate a progress callback so it is not called more than once per interval."""
    last = [0.0]

    def decorator(func: Callable[..., None]) -> Callable[..., None]:
        def wrapper(*args: Any, **kwargs: Any) -> None:
            now = time.monotonic()
            if now - last[0] >= seconds:
                last[0] = now
                func(*args, **kwargs)

        return wrapper

    return decorator
