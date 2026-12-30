"""GTK 3 + WebKit2 desktop shell for RiceHub.

The window only hosts the local HTML/CSS/JS interface and exposes a small
asynchronous JSON bridge to the Python backend (:mod:`ricehub.api`). All
network and filesystem work happens on worker threads, then results are
delivered back to JavaScript on the GTK main loop.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")

from gi.repository import Gdk, GLib, Gtk, WebKit2  # noqa: E402

from . import __version__, config  # noqa: E402
from .api import ALLOWED_METHODS, Api, ApiError  # noqa: E402

logger = logging.getLogger("ricehub.app")

WINDOW_WIDTH = 1440
WINDOW_HEIGHT = 900
MIN_WIDTH = 1020
MIN_HEIGHT = 640


def _rgba(hex_color: str, alpha: float = 1.0) -> Gdk.RGBA:
    color = Gdk.RGBA()
    color.red = int(hex_color[1:3], 16) / 255.0
    color.green = int(hex_color[3:5], 16) / 255.0
    color.blue = int(hex_color[5:7], 16) / 255.0
    color.alpha = alpha
    return color


class RiceHubWindow:
    def __init__(self, debug: bool = False) -> None:
        self.debug = debug
        self._alive = True
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ricehub-api")

        # ---------------------------------------------------------------- window
        self.window = Gtk.Window(title="RiceHub")
        self.window.set_default_size(WINDOW_WIDTH, WINDOW_HEIGHT)
        self.window.set_size_request(MIN_WIDTH, MIN_HEIGHT)
        self.window.set_position(Gtk.WindowPosition.CENTER)
        self.window.set_wmclass("ricehub", "RiceHub")
        self.window.connect("delete-event", self._on_delete)
        self.window.connect("destroy", self._on_destroy)
        icon_path = config.ASSETS_DIR / "icon.png"
        if not icon_path.is_file():
            icon_path = config.ASSETS_DIR / "icon.svg"
        if icon_path.is_file():
            try:
                Gtk.Window.set_default_icon_from_file(str(icon_path))
                self.window.set_icon_from_file(str(icon_path))
            except GLib.Error as exc:  # pragma: no cover - cosmetic
                logger.debug("Icône indisponible : %s", exc)

        self._install_css()

        # ----------------------------------------------------------------- webview
        self.content_manager = WebKit2.UserContentManager()
        self.content_manager.register_script_message_handler("ricehub")
        self.content_manager.connect("script-message-received::ricehub", self._on_script_message)

        self.webview = WebKit2.WebView.new_with_user_content_manager(self.content_manager)
        self.webview.set_background_color(_rgba("#1d1d1c"))
        self.webview.connect("decide-policy", self._on_decide_policy)
        self.webview.connect("create", self._on_create_window)
        self.webview.connect("context-menu", self._on_context_menu)
        self.webview.connect("load-failed", self._on_load_failed)
        self.webview.connect("web-process-terminated", self._on_web_process_terminated)
        settings = self.webview.get_settings()
        settings.set_allow_file_access_from_file_urls(True)
        settings.set_enable_javascript(True)
        settings.set_javascript_can_open_windows_automatically(False)
        settings.set_javascript_can_access_clipboard(False)
        settings.set_enable_developer_extras(bool(debug))
        settings.set_enable_write_console_messages_to_stdout(bool(debug))
        settings.set_enable_media(False)
        settings.set_enable_mediasource(False)
        settings.set_enable_webaudio(False)
        settings.set_enable_webgl(False)
        settings.set_enable_back_forward_navigation_gestures(False)
        try:
            settings.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.ALWAYS)
        except Exception:  # pragma: no cover - depends on WebKit build
            pass

        # ------------------------------------------------------------------- api
        self.api = Api(
            emit=self._emit_from_thread,
            open_uri=self._open_uri,
            quit_app=self._quit_from_thread,
        )

        self.window.add(self.webview)
        self.window.show_all()

        index = config.UI_DIR / "index.html"
        self.webview.load_uri(index.resolve().as_uri())

    # ------------------------------------------------------------------ styling
    def _install_css(self) -> None:
        provider = Gtk.CssProvider()
        css = b"""
        window, window.background {
            background-color: #1d1d1c;
        }
        webkitwebview {
            background-color: #1d1d1c;
        }
        """
        try:
            provider.load_from_data(css)
            screen = Gdk.Screen.get_default()
            if screen is not None:
                Gtk.StyleContext.add_provider_for_screen(
                    screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
        except GLib.Error as exc:  # pragma: no cover - cosmetic
            logger.debug("Feuille de style GTK ignorée : %s", exc)

    # ---------------------------------------------------------------- lifecycle
    def _on_delete(self, *_args: Any) -> bool:
        return False

    def _on_destroy(self, *_args: Any) -> None:
        self._alive = False
        self._pool.shutdown(wait=False, cancel_futures=True)
        Gtk.main_quit()

    def _quit_from_thread(self) -> None:
        GLib.idle_add(self._quit_now)

    def _quit_now(self) -> bool:
        if self._alive:
            self.window.close()
        return False

    # ------------------------------------------------------------- JS evaluation
    def _eval(self, script: str) -> None:
        if not self._alive:
            return
        try:
            self.webview.evaluate_javascript(script, -1, None, None, None, self._on_eval_done, None)
        except Exception:  # pragma: no cover - defensive
            logger.exception("Échec de l'évaluation JavaScript")

    def _on_eval_done(self, view: WebKit2.WebView, result: Any, _data: Any) -> None:
        try:
            view.evaluate_javascript_finish(result)
        except GLib.Error as exc:
            # Happens harmlessly when the page navigates while a call is pending.
            if self.debug:
                logger.debug("JS non exécuté : %s", exc.message)

    # -------------------------------------------------------------- bridge: in
    def _on_script_message(self, _manager: Any, js_result: Any) -> None:
        try:
            raw = js_result.get_js_value().to_string()
        except Exception:
            logger.warning("Message natif illisible")
            return
        self._handle_message(raw)

    def _handle_message(self, raw: str) -> None:
        try:
            message = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("Message natif JSON invalide")
            return
        if not isinstance(message, dict):
            return
        request_id = message.get("id")
        method = message.get("method")
        params = message.get("params")
        if not isinstance(request_id, (int, float)) or isinstance(request_id, bool):
            return
        if not isinstance(method, str):
            return
        if not isinstance(params, dict):
            params = {}
        if method not in ALLOWED_METHODS:
            self._deliver({"id": request_id, "ok": False, "error": "Action inconnue."})
            return
        if not self._alive:
            return
        try:
            self._pool.submit(self._work, request_id, method, params)
        except RuntimeError:
            # Pool already shut down while the window is closing.
            pass

    def _work(self, request_id: Any, method: str, params: dict[str, Any]) -> None:
        try:
            result = self.api.handle(method, params)
            response: dict[str, Any] = {"id": request_id, "ok": True, "result": result}
        except ApiError as exc:
            response = {"id": request_id, "ok": False, "error": str(exc)}
        except Exception as exc:  # pragma: no cover - unexpected
            logger.exception("Erreur non gérée dans %s", method)
            response = {"id": request_id, "ok": False, "error": "Erreur inattendue : " + str(exc)}
        GLib.idle_add(self._deliver, response)

    def _deliver(self, response: dict[str, Any]) -> bool:
        if self._alive:
            payload = json.dumps(response, ensure_ascii=True)
            self._eval(f"window.__ricehubResolve({payload});")
        return False

    # ------------------------------------------------------------- bridge: out
    def _emit_from_thread(self, event: str, payload: dict[str, Any]) -> None:
        if not self._alive:
            return
        try:
            GLib.idle_add(self._deliver_event, event, payload)
        except Exception:  # pragma: no cover - during shutdown
            pass

    def _deliver_event(self, event: str, payload: dict[str, Any]) -> bool:
        if self._alive:
            event_js = json.dumps(str(event), ensure_ascii=True)
            payload_js = json.dumps(payload, ensure_ascii=True)
            self._eval(f"window.__ricehubEvent({event_js}, {payload_js});")
        return False

    # ------------------------------------------------------------ uri handling
    def _open_uri(self, uri: str) -> bool:
        scheme = urllib.parse.urlparse(uri).scheme.lower()
        if scheme not in ("https", "http", "file"):
            return False
        try:
            if Gtk.show_uri_on_window(self.window, uri, Gdk.CURRENT_TIME):
                return True
        except Exception as exc:
            logger.info("Gtk.show_uri_on_window a échoué (%s) : %s", uri, exc)
        try:
            if scheme == "file":
                return False
            return bool(webbrowser.open(uri))
        except Exception:
            return False

    def _on_decide_policy(self, _webview: Any, decision: Any, decision_type: Any) -> bool:
        if decision_type == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            if isinstance(decision, WebKit2.NavigationPolicyDecision):
                action = decision.get_navigation_action()
                if action.get_navigation_type() == WebKit2.NavigationType.LINK_CLICKED:
                    uri = action.get_request().get_uri() or ""
                    decision.ignore()
                    if urllib.parse.urlparse(uri).scheme.lower() in ("http", "https"):
                        self._open_uri(uri)
                    return True
            return False
        if decision_type == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            if isinstance(decision, WebKit2.NavigationPolicyDecision):
                action = decision.get_navigation_action()
                uri = action.get_request().get_uri() or ""
                decision.ignore()
                if urllib.parse.urlparse(uri).scheme.lower() in ("http", "https"):
                    self._open_uri(uri)
                return True
            return False
        return False

    def _on_create_window(self, *_args: Any) -> Any:
        return None

    def _on_context_menu(self, *_args: Any) -> bool:
        # Disable WebKit's default (English, browser-oriented) context menu.
        return True

    # ----------------------------------------------------------------- errors
    def _on_load_failed(self, _webview: Any, _event: Any, uri: str, error: Any) -> bool:
        logger.error("Échec du chargement de l'interface (%s) : %s", uri, error)
        return False

    def _on_web_process_terminated(self, _webview: Any, reason: Any) -> None:
        logger.error("Le processus web s'est arrêté : %s", reason)
        # Transparent recovery for a crashed renderer.
        if self._alive:
            try:
                GLib.timeout_add(400, self._reload_ui)
            except Exception:  # pragma: no cover
                pass

    def _reload_ui(self) -> bool:
        if self._alive:
            self.webview.reload()
        return False


def _configure_logging(debug: bool) -> None:
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if not debug:
        logging.getLogger("ricehub.github").setLevel(logging.WARNING)


def run(debug: bool | None = None) -> int:
    if debug is None:
        debug = os.environ.get("RICEHUB_DEBUG", "").strip() not in ("", "0", "false", "False")
    _configure_logging(debug)

    GLib.set_prgname("ricehub")
    GLib.set_application_name("RiceHub")

    if not (config.UI_DIR / "index.html").is_file():
        print(
            "RiceHub : interface introuvable (ui/index.html). "
            "Réinstalle l'application avec install.sh.",
            file=sys.stderr,
        )
        return 1

    config.ensure_dirs()
    try:
        window = RiceHubWindow(debug=debug)
    except Exception as exc:  # pragma: no cover - startup failure
        print(f"RiceHub : impossible de démarrer l'interface graphique : {exc}", file=sys.stderr)
        return 1
    logger.info("RiceHub %s prêt (source : %s)", __version__, config.DEFAULT_SOURCE)
    try:
        Gtk.main()
    except KeyboardInterrupt:
        return 130
    finally:
        if window._alive:
            window._alive = False
            window._pool.shutdown(wait=False, cancel_futures=True)
    return 0
