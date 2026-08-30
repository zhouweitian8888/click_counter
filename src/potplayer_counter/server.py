from __future__ import annotations

from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse
import json
import logging
import threading

from .config import ConfigManager
from .security import PasswordMaterial, new_session_token, verify_password
from .utils import app_root, normalize_path, utc_iso

if TYPE_CHECKING:
    from .library import LibraryScanner
    from .monitor import PotPlayerMonitor
    from .store import LibraryStoreCollection


SESSION_COOKIE_NAME = "potplayer_counter_session"


class ApiServer(ThreadingHTTPServer):
    def __init__(self, server_address: tuple[str, int], handler: type[BaseHTTPRequestHandler], service: "ApplicationService") -> None:
        super().__init__(server_address, handler)
        self.service = service


class ApplicationRequestHandler(BaseHTTPRequestHandler):
    server: ApiServer

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/bootstrap":
            self._json(self.server.service.api_bootstrap(self._session_token()))
            return
        if parsed.path == "/api/summary":
            self._json(
                self.server.service.api_summary(
                    token=self._session_token(),
                    root=parse_qs(parsed.query).get("root", [""])[0],
                )
            )
            return
        if parsed.path == "/api/videos":
            params = parse_qs(parsed.query)
            self._json(
                self.server.service.api_videos(
                    token=self._session_token(),
                    root=params.get("root", [""])[0],
                    search=params.get("search", [""])[0],
                    directory=params.get("directory", [""])[0],
                    filter_mode=params.get("filter", ["all"])[0],
                    sort_key=params.get("sort", ["last_watched_at"])[0],
                    sort_dir=params.get("dir", ["desc"])[0],
                )
            )
            return
        if parsed.path == "/api/config":
            self._json(self.server.service.api_config(self._session_token()))
            return
        if parsed.path == "/":
            self._serve_static("index.html", "text/html; charset=utf-8")
            return
        if parsed.path == "/app.js":
            self._serve_static("app.js", "application/javascript; charset=utf-8")
            return
        if parsed.path == "/styles.css":
            self._serve_static("styles.css", "text/css; charset=utf-8")
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        payload = self._read_json_body()
        if parsed.path == "/api/auth/setup":
            token = self.server.service.setup_password(str(payload.get("password", "")))
            self._json_with_session_cookie({"ok": True, "configured": True}, token)
            return
        if parsed.path == "/api/auth/login":
            token = self.server.service.login(str(payload.get("password", "")))
            self._json_with_session_cookie({"ok": True}, token)
            return
        if parsed.path == "/api/auth/logout":
            self.server.service.logout(self._session_token())
            self._json_with_session_cookie({"ok": True}, "")
            return
        if parsed.path == "/api/config":
            self._json(self.server.service.update_config(self._session_token(), payload))
            return
        if parsed.path == "/api/library/add":
            self._json(self.server.service.add_library(self._session_token(), str(payload.get("root", ""))))
            return
        if parsed.path == "/api/library/remove":
            self._json(self.server.service.remove_library(self._session_token(), str(payload.get("root", ""))))
            return
        if parsed.path == "/api/library/rescan":
            self._json(self.server.service.request_rescan(self._session_token()))
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def log_message(self, fmt: str, *args: object) -> None:
        _ = (fmt, args)

    def _read_json_body(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _session_token(self) -> str:
        cookie_header = self.headers.get("Cookie", "")
        if not cookie_header:
            return self.headers.get("X-Session-Token", "")
        cookie = SimpleCookie()
        cookie.load(cookie_header)
        morsel = cookie.get(SESSION_COOKIE_NAME)
        return morsel.value if morsel else self.headers.get("X-Session-Token", "")

    def _json(self, payload: object, status: HTTPStatus = HTTPStatus.OK, *, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json_with_session_cookie(self, payload: object, token: str) -> None:
        cookie = f"{SESSION_COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Strict" if token else f"{SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"
        self._json(payload, extra_headers={"Set-Cookie": cookie})

    def _serve_static(self, name: str, content_type: str) -> None:
        file_path = app_root() / "src" / "potplayer_counter" / "static" / name
        if not file_path.exists():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = file_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ServerThread(threading.Thread):
    def __init__(self, service: "ApplicationService", host: str, port: int) -> None:
        super().__init__(name="http-server", daemon=True)
        self.service = service
        self.host = host
        self.port = port
        self.httpd = ApiServer((host, port), ApplicationRequestHandler, service)

    def run(self) -> None:
        logging.info("HTTP server thread entering serve_forever on %s:%s", self.host, self.port)
        try:
            self.httpd.serve_forever(poll_interval=0.5)
        except Exception:  # noqa: BLE001
            logging.exception("HTTP server thread crashed")
            raise

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class ApplicationService:
    def __init__(self, config_manager: ConfigManager, store: "LibraryStoreCollection", monitor: "PotPlayerMonitor", scanner: "LibraryScanner") -> None:
        self.config_manager = config_manager
        self.store = store
        self.monitor = monitor
        self.scanner = scanner
        self._config = config_manager.load()
        self._sessions: set[str] = set()

    @property
    def config(self):
        return self._config

    def api_bootstrap(self, token: str) -> dict[str, object]:
        return {
            "authenticated": self._is_authenticated(token),
            "password_configured": bool(self.config.password_salt_b64 and self.config.password_hash_b64),
            "library_roots": self.config.resolved_library_roots,
        }

    def api_summary(self, token: str, root: str) -> dict[str, object]:
        self._require_auth(token)
        normalized_root = self._require_root(root)
        payload = self.store.summary(normalized_root)
        payload["directories"] = self.store.list_directories(normalized_root)
        payload["library_root"] = normalized_root
        payload["active_session"] = self.monitor.snapshot()
        payload["scan_status"] = {
            "running": self.scanner.status.running,
            "last_started_at": self.scanner.status.last_started_at,
            "last_finished_at": self.scanner.status.last_finished_at,
            "last_error": self.scanner.status.last_error,
            "indexed_files": self.scanner.status.indexed_files,
        }
        payload["generated_at"] = utc_iso()
        return payload

    def api_videos(
        self,
        *,
        token: str,
        root: str,
        search: str,
        directory: str,
        filter_mode: str,
        sort_key: str,
        sort_dir: str,
    ) -> dict[str, object]:
        self._require_auth(token)
        normalized_root = self._require_root(root)
        rows = self.store.videos(
            root=normalized_root,
            search=search,
            directory=directory,
            filter_mode=filter_mode,
            sort_key=sort_key,
            sort_dir=sort_dir,
        )
        return {
            "items": rows,
            "count": len(rows),
            "library_root": normalized_root,
            "generated_at": utc_iso(),
        }

    def api_config(self, token: str) -> dict[str, object]:
        self._require_auth(token)
        return self.config.to_public_dict()

    def setup_password(self, password: str) -> str:
        password = password.strip()
        if len(password) < 4:
            raise ValueError("密码至少需要 4 个字符")
        material = PasswordMaterial.from_password(password)
        updated = self.config_manager.update(
            {
                "password_salt_b64": material.salt_b64,
                "password_hash_b64": material.password_hash_b64,
            }
        )
        self._config = updated
        self.store.update_config(updated)
        self.store.unlock(password)
        self.scanner.request_rescan()
        token = new_session_token()
        self._sessions.add(token)
        return token

    def login(self, password: str) -> str:
        if not self.config.password_salt_b64 or not self.config.password_hash_b64:
            raise ValueError("尚未设置密码")
        if not verify_password(password, self.config.password_salt_b64, self.config.password_hash_b64):
            raise PermissionError("密码错误")
        self.store.unlock(password)
        if self.config.rescan_on_startup:
            self.scanner.request_rescan()
        token = new_session_token()
        self._sessions.add(token)
        return token

    def logout(self, token: str) -> None:
        if token in self._sessions:
            self._sessions.remove(token)
        if not self._sessions:
            self.store.flush_all()
            self.store.lock()

    def update_config(self, token: str, payload: dict[str, object]) -> dict[str, object]:
        self._require_auth(token)
        allowed = {
            "potplayer_dpl_path": payload.get("potplayer_dpl_path", self.config.potplayer_dpl_path),
            "watch_threshold_seconds": payload.get("watch_threshold_seconds", self.config.watch_threshold_seconds),
            "idle_timeout_seconds": payload.get("idle_timeout_seconds", self.config.idle_timeout_seconds),
            "poll_interval_seconds": payload.get("poll_interval_seconds", self.config.poll_interval_seconds),
            "server_port": payload.get("server_port", self.config.server_port),
            "rescan_on_startup": payload.get("rescan_on_startup", self.config.rescan_on_startup),
            "ffprobe_path": payload.get("ffprobe_path", self.config.ffprobe_path),
            "library_roots": payload.get("library_roots", self.config.library_roots),
            "password_salt_b64": self.config.password_salt_b64,
            "password_hash_b64": self.config.password_hash_b64,
        }
        self._config = self.config_manager.update(allowed)
        self.monitor.update_config(self._config)
        self.scanner.update_config(self._config)
        self.store.update_config(self._config)
        return self.api_config(token)

    def add_library(self, token: str, root: str) -> dict[str, object]:
        self._require_auth(token)
        normalized = self.store.add_library(root)
        roots = list(self.config.resolved_library_roots)
        if normalized not in roots:
            roots.append(normalized)
        self._config = self.config_manager.update({"library_roots": roots})
        self.monitor.update_config(self._config)
        self.scanner.update_config(self._config)
        self.store.update_config(self._config)
        self.scanner.request_rescan()
        return self.api_bootstrap(token)

    def remove_library(self, token: str, root: str) -> dict[str, object]:
        self._require_auth(token)
        normalized = self.store.remove_library(root)
        roots = [item for item in self.config.resolved_library_roots if item != normalized]
        self._config = self.config_manager.update({"library_roots": roots})
        self.monitor.update_config(self._config)
        self.scanner.update_config(self._config)
        self.store.update_config(self._config)
        return self.api_bootstrap(token)

    def request_rescan(self, token: str) -> dict[str, object]:
        self._require_auth(token)
        self.scanner.request_rescan()
        return {"ok": True, "requested_at": utc_iso()}

    def _is_authenticated(self, token: str) -> bool:
        if not self.config.password_salt_b64 or not self.config.password_hash_b64:
            return False
        return token in self._sessions

    def _require_auth(self, token: str) -> None:
        if not self.config.password_salt_b64 or not self.config.password_hash_b64:
            raise PermissionError("尚未设置密码")
        if token not in self._sessions:
            raise PermissionError("请先输入密码")

    def _require_root(self, root: str) -> str:
        normalized = normalize_path(root)
        if normalized not in self.config.resolved_library_roots:
            raise ValueError("请先选择已跟踪的视频库")
        return normalized
