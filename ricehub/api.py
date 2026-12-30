"""JSON-RPC style API consumed by the WebKit UI.

Keeping this layer free of GTK imports makes it easy to unit-test every
operation without opening a window.
"""

from __future__ import annotations

import logging
import threading
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Callable

from . import __version__, config
from .catalog import CatalogError, CatalogService, parse_source
from .manager import ID_RE, ManagerError, RiceManager

logger = logging.getLogger("ricehub.api")

ALLOWED_METHODS = {
    "app.bootstrap",
    "catalog.refresh",
    "rice.favorite",
    "rice.download",
    "rice.plan",
    "rice.apply",
    "rice.restore",
    "rice.remove",
    "settings.update",
    "external.open",
    "folder.open",
    "app.quit",
}


class ApiError(Exception):
    """Error safe to show to the user."""


def _default_open_uri(uri: str) -> bool:
    try:
        return bool(webbrowser.open(uri))
    except Exception:
        return False


class Api:
    def __init__(
        self,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
        open_uri: Callable[[str], bool] | None = None,
        quit_app: Callable[[], None] | None = None,
    ) -> None:
        config.ensure_dirs()
        self.emit = emit or (lambda event, payload: None)
        self.open_uri = open_uri or _default_open_uri
        self.quit_app = quit_app
        self._lock = threading.RLock()
        self._settings = self._load_settings()
        self.manager = RiceManager()
        self.catalog_service = CatalogService()
        self._catalog: dict[str, Any] | None = None
        cached = self.catalog_service.cached(self._settings["source"])
        if cached:
            self._catalog = cached

    # -- settings --------------------------------------------------------------
    @staticmethod
    def _load_settings() -> dict[str, str]:
        raw = config.load_json(config.settings_path(), None)
        source = config.DEFAULT_SOURCE
        token = ""
        if isinstance(raw, dict):
            candidate = raw.get("source")
            if isinstance(candidate, str) and candidate.strip():
                try:
                    source = parse_source(candidate)["full_name"]
                except CatalogError:
                    source = config.DEFAULT_SOURCE
            token_value = raw.get("token")
            if isinstance(token_value, str):
                token = token_value.strip()
        return {"source": source, "token": token}

    def _save_settings(self) -> None:
        config.atomic_write_json(config.settings_path(), self._settings, mode=0o600)

    def public_settings(self) -> dict[str, Any]:
        source = self._settings["source"]
        return {
            "source": source,
            "sourceUrl": f"https://github.com/{source}",
            "hasToken": bool(self._settings["token"]),
            "defaultSource": config.DEFAULT_SOURCE,
            "appVersion": __version__,
            "targetHome": str(config.target_home()),
            "dataDir": str(config.data_dir()),
            "configDir": str(config.config_dir()),
            "cacheDir": str(config.cache_dir()),
        }

    # -- helpers ---------------------------------------------------------------
    def _find_rice(self, rice_id: str) -> dict[str, Any]:
        if not isinstance(rice_id, str) or not ID_RE.match(rice_id):
            raise ApiError("Identifiant de rice invalide.")
        with self._lock:
            catalog = self._catalog
        if isinstance(catalog, dict):
            for rice in catalog.get("rices", []):
                if isinstance(rice, dict) and rice.get("id") == rice_id:
                    return rice
        # Rice removed from the remote index but still downloaded locally.
        with self._lock:
            download = self.manager.public_state()["downloads"].get(rice_id)
        if isinstance(download, dict) and isinstance(download.get("rice"), dict):
            snapshot = dict(download["rice"])
            snapshot.setdefault("id", rice_id)
            if not snapshot.get("displayTitle"):
                snapshot["displayTitle"] = f"[{snapshot.get('wm', 'Rice')}] {snapshot.get('title', rice_id)}"
            return snapshot
        raise ApiError("Ce rice est introuvable dans le catalogue. Actualise la source GitHub puis réessaie.")

    def _progress_emitter(self, rice_id: str) -> Callable[[dict[str, Any]], None]:
        def progress(payload: dict[str, Any]) -> None:
            event = {"id": rice_id}
            event.update(payload)
            self.emit("download.progress", event)

        return progress

    def _open_folder(self, path: Path) -> None:
        if not path.is_dir():
            raise ApiError("Ce dossier n'existe pas (il a peut-être été supprimé).")
        if not self.open_uri(path.resolve().as_uri()):
            raise ApiError("Impossible d'ouvrir le gestionnaire de fichiers.")

    # -- methods ---------------------------------------------------------------
    def _bootstrap(self, _params: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cached = self._catalog or self.catalog_service.cached(self._settings["source"])
            if cached:
                self._catalog = cached
            return {
                "settings": self.public_settings(),
                "state": self.manager.public_state(),
                "catalog": cached,
                "targetHome": str(config.target_home()),
            }

    def _refresh_catalog(self, params: dict[str, Any]) -> dict[str, Any]:
        force = bool(params.get("force", False))
        with self._lock:
            source = self._settings["source"]
            token = self._settings["token"]
            result = self.catalog_service.refresh(source, token=token, force=force)
            self._catalog = result
            return result

    def _favorite(self, params: dict[str, Any]) -> dict[str, Any]:
        rice_id = params.get("id")
        favorite = params.get("favorite")
        if favorite is not None and not isinstance(favorite, bool):
            raise ApiError("Valeur de favori invalide.")
        if not isinstance(rice_id, str) or not ID_RE.match(rice_id):
            raise ApiError("Identifiant de rice invalide.")
        self._find_rice(rice_id)
        state = self.manager.toggle_favorite(rice_id, favorite)
        self.emit("state.updated", {"state": state})
        return {"state": state}

    def _download(self, params: dict[str, Any]) -> dict[str, Any]:
        rice = self._find_rice(params.get("id"))
        token = self._settings["token"]
        entry = self.manager.download(rice, token=token, progress=self._progress_emitter(rice["id"]))
        state = self.manager.public_state()
        self.emit("state.updated", {"state": state})
        return {"entry": entry, "state": state}

    def _plan(self, params: dict[str, Any]) -> dict[str, Any]:
        rice = self._find_rice(params.get("id"))
        token = self._settings["token"]
        plan = self.manager.plan_for(rice, token=token, progress=self._progress_emitter(rice["id"]))
        state = self.manager.public_state()
        self.emit("state.updated", {"state": state})
        return {"plan": plan, "state": state}

    def _apply(self, params: dict[str, Any]) -> dict[str, Any]:
        rice = self._find_rice(params.get("id"))
        token = self._settings["token"]
        result = self.manager.apply(rice, token=token, progress=self._progress_emitter(rice["id"]))
        state = self.manager.public_state()
        self.emit("state.updated", {"state": state})
        return {"result": result, "state": state}

    def _restore(self, params: dict[str, Any]) -> dict[str, Any]:
        result = self.manager.restore_backup(params.get("backupId"))
        state = self.manager.public_state()
        self.emit("state.updated", {"state": state})
        return {"result": result, "state": state}

    def _remove(self, params: dict[str, Any]) -> dict[str, Any]:
        rice_id = params.get("id")
        if not isinstance(rice_id, str) or not ID_RE.match(rice_id):
            raise ApiError("Identifiant de rice invalide.")
        state = self.manager.remove(rice_id)
        self.emit("state.updated", {"state": state})
        return {"state": state}

    def _settings_update(self, params: dict[str, Any]) -> dict[str, Any]:
        raw_source = params.get("source")
        if not isinstance(raw_source, str):
            raise ApiError("Indique un dépôt GitHub source.")
        parsed = parse_source(raw_source)
        new_source = parsed["full_name"]

        with self._lock:
            old = dict(self._settings)
            new_token = old["token"]
            if params.get("clearToken") is True:
                new_token = ""
            token_value = params.get("token")
            if isinstance(token_value, str) and token_value.strip():
                new_token = token_value.strip()
            if new_source == old["source"] and new_token == old["token"]:
                cached = self._catalog or self.catalog_service.cached(new_source)
                return {
                    "settings": self.public_settings(),
                    "state": self.manager.public_state(),
                    "catalog": cached,
                    "changed": False,
                }

            # Only commit settings after GitHub answered: a typo in the repo
            # name never leaves the app pointing at a broken source.
            catalog = self.catalog_service.refresh(
                new_source, token=new_token, force=(new_source != old["source"])
            )
            if catalog.get("offline"):
                raise ApiError(str(catalog.get("error") or "Impossible de charger ce dépôt GitHub."))
            self._settings = {"source": new_source, "token": new_token}
            try:
                self._save_settings()
            except OSError as exc:
                self._settings = old
                raise ApiError("Impossible d'enregistrer les paramètres : " + str(exc)) from exc
            self._catalog = catalog
            return {
                "settings": self.public_settings(),
                "state": self.manager.public_state(),
                "catalog": catalog,
                "changed": True,
            }

    def _external_open(self, params: dict[str, Any]) -> dict[str, Any]:
        url = params.get("url")
        if not isinstance(url, str):
            raise ApiError("Lien externe invalide.")
        try:
            parsed = urllib.parse.urlparse(url)
        except ValueError as exc:
            raise ApiError("Lien externe invalide.") from exc
        if parsed.scheme != "https" or not parsed.netloc:
            raise ApiError("Seuls les liens HTTPS peuvent être ouverts.")
        if not self.open_uri(url):
            raise ApiError("Impossible d'ouvrir le navigateur.")
        return {"opened": True}

    def _folder_open(self, params: dict[str, Any]) -> dict[str, Any]:
        target = params.get("target")
        if target == "download":
            rice_id = params.get("id")
            if not isinstance(rice_id, str) or not ID_RE.match(rice_id):
                raise ApiError("Identifiant de rice invalide.")
            state = self.manager.public_state()
            download = state["downloads"].get(rice_id)
            if not isinstance(download, dict):
                raise ApiError("Ce rice n'est pas téléchargé.")
            self._open_folder(Path(str(download.get("path") or "")))
            return {"opened": True}
        if target == "data":
            self._open_folder(config.data_dir())
            return {"opened": True}
        if target == "backups":
            self._open_folder(config.backups_dir())
            return {"opened": True}
        raise ApiError("Dossier inconnu.")

    def _quit(self, _params: dict[str, Any]) -> dict[str, Any]:
        if self.quit_app:
            self.quit_app()
        return {"ok": True}

    # -- dispatch --------------------------------------------------------------
    def handle(self, method: str, params: dict[str, Any] | None = None) -> Any:
        if method not in ALLOWED_METHODS:
            raise ApiError("Action inconnue.")
        params = params if isinstance(params, dict) else {}
        handlers = {
            "app.bootstrap": self._bootstrap,
            "catalog.refresh": self._refresh_catalog,
            "rice.favorite": self._favorite,
            "rice.download": self._download,
            "rice.plan": self._plan,
            "rice.apply": self._apply,
            "rice.restore": self._restore,
            "rice.remove": self._remove,
            "settings.update": self._settings_update,
            "external.open": self._external_open,
            "folder.open": self._folder_open,
            "app.quit": self._quit,
        }
        try:
            return handlers[method](params)
        except ApiError:
            raise
        except (CatalogError, ManagerError) as exc:
            raise ApiError(str(exc)) from exc
        except Exception as exc:  # keep details in the log, show something readable
            logger.exception("Unhandled error in %s", method)
            raise ApiError("Une erreur inattendue est survenue : " + str(exc)) from exc
