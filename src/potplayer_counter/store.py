from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading

from .config import AppConfig
from .utils import join_root_and_relative, normalize_path, path_under_root, relative_to_root
from .vault import LibraryVault


@dataclass(slots=True)
class PendingSession:
    path: str
    started_at: str
    ended_at: str
    watched_seconds: float
    play_counted: bool
    threshold_seconds: int
    max_playtime_ms: int | None
    last_playtime_ms: int | None
    media_progress_seconds: float | None = None
    duration_seconds: float | None = None
    duration_status: str = "unknown"
    source: str = "potplayer_dpl"
    in_library: bool = False


class LibraryStoreCollection:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._lock = threading.RLock()
        self._password: str | None = None
        self._vaults: dict[str, LibraryVault] = {}
        self._pending_sessions: list[PendingSession] = []

    @property
    def unlocked(self) -> bool:
        return self._password is not None

    def update_config(self, config: AppConfig) -> None:
        with self._lock:
            self.config = config
            configured = set(config.resolved_library_roots)
            for root in list(self._vaults):
                if root not in configured:
                    self._vaults[root].close(self._password)
                    del self._vaults[root]
            if self._password:
                for root in configured:
                    self._get_or_open_vault(root)

    def unlock(self, password: str) -> None:
        with self._lock:
            self._password = password
            for root in self.config.resolved_library_roots:
                self._get_or_open_vault(root)
            self._flush_pending_sessions()

    def lock(self) -> None:
        with self._lock:
            for vault in self._vaults.values():
                vault.close(self._password)
            self._vaults.clear()
            self._password = None

    def flush_all(self) -> None:
        with self._lock:
            if not self._password:
                return
            for vault in self._vaults.values():
                vault.flush(self._password)

    def libraries(self) -> list[str]:
        return list(self.config.resolved_library_roots)

    def add_library(self, root: str) -> str:
        normalized = normalize_path(root)
        if not Path(normalized).exists():
            raise FileNotFoundError("视频库目录不存在")
        roots = list(self.config.resolved_library_roots)
        if normalized not in roots:
            roots.append(normalized)
        return normalized

    def remove_library(self, root: str) -> str:
        normalized = normalize_path(root)
        with self._lock:
            vault = self._vaults.pop(normalized, None)
            if vault:
                vault.close(self._password)
        return normalized

    def begin_scan(self, root: str) -> None:
        vault = self.require_vault(root)
        vault.database.mark_all_library_missing()
        vault.mark_dirty()

    def upsert_scanned_video(
        self,
        *,
        root: str,
        absolute_path: str,
        file_size: int | None,
        modified_time: str | None,
        duration_seconds: float | None,
        duration_status: str,
        last_indexed_at: str,
    ) -> None:
        vault = self.require_vault(root)
        relative_path = relative_to_root(absolute_path, root)
        relative_dir = str(Path(relative_path).parent).replace(".", "")
        vault.database.upsert_video(
            path=relative_path,
            file_name=Path(relative_path).name,
            directory_path=relative_dir or "",
            file_size=file_size,
            modified_time=modified_time,
            duration_seconds=duration_seconds,
            duration_status=duration_status,
            in_library=True,
            last_indexed_at=last_indexed_at,
        )
        vault.mark_dirty()

    def finish_scan(self, root: str) -> None:
        vault = self.require_vault(root)
        vault.flush(self._password)

    def record_session(
        self,
        *,
        path: str,
        started_at: str,
        ended_at: str,
        watched_seconds: float,
        play_counted: bool,
        threshold_seconds: int,
        max_playtime_ms: int | None,
        last_playtime_ms: int | None,
    ) -> bool:
        root = self.matching_root(path)
        if not root:
            return False

        if not self._password:
            self._pending_sessions.append(
                PendingSession(
                    path=normalize_path(path),
                    started_at=started_at,
                    ended_at=ended_at,
                    watched_seconds=watched_seconds,
                    play_counted=play_counted,
                    threshold_seconds=threshold_seconds,
                    max_playtime_ms=max_playtime_ms,
                    last_playtime_ms=last_playtime_ms,
                )
            )
            return True

        self._record_session_to_vault(
            root=root,
            path=normalize_path(path),
            started_at=started_at,
            ended_at=ended_at,
            watched_seconds=watched_seconds,
            play_counted=play_counted,
            threshold_seconds=threshold_seconds,
            max_playtime_ms=max_playtime_ms,
            last_playtime_ms=last_playtime_ms,
        )
        return True

    def record_player_session(
        self,
        *,
        path: str,
        started_at: str,
        ended_at: str,
        watched_seconds: float,
        media_progress_seconds: float,
        threshold_seconds: int,
        max_playtime_ms: int | None,
        last_playtime_ms: int | None,
        duration_seconds: float | None,
        source: str = "self_player",
    ) -> bool:
        root = self.matching_root(path)
        if not root:
            return False

        normalized_path = normalize_path(path)
        play_counted = watched_seconds >= threshold_seconds
        if duration_seconds and duration_seconds <= threshold_seconds:
            progress_ratio = (max_playtime_ms or 0) / max(1.0, duration_seconds * 1000.0)
            play_counted = play_counted or progress_ratio >= 0.85

        if not self._password:
            self._pending_sessions.append(
                PendingSession(
                    path=normalized_path,
                    started_at=started_at,
                    ended_at=ended_at,
                    watched_seconds=watched_seconds,
                    play_counted=play_counted,
                    threshold_seconds=threshold_seconds,
                    max_playtime_ms=max_playtime_ms,
                    last_playtime_ms=last_playtime_ms,
                    media_progress_seconds=media_progress_seconds,
                    duration_seconds=duration_seconds,
                    duration_status="ok" if duration_seconds else "unknown",
                    source=source,
                    in_library=True,
                )
            )
            return True

        self._record_session_to_vault(
            root=root,
            path=normalized_path,
            started_at=started_at,
            ended_at=ended_at,
            watched_seconds=watched_seconds,
            play_counted=play_counted,
            threshold_seconds=threshold_seconds,
            max_playtime_ms=max_playtime_ms,
            last_playtime_ms=last_playtime_ms,
            media_progress_seconds=media_progress_seconds,
            duration_seconds=duration_seconds,
            duration_status="ok" if duration_seconds else "unknown",
            source=source,
            in_library=True,
        )
        return True

    def summary(self, root: str) -> dict[str, object]:
        vault = self.require_vault(root)
        return vault.database.summary()

    def list_directories(self, root: str) -> list[str]:
        vault = self.require_vault(root)
        values: list[str] = []
        for directory in vault.database.list_directories():
            values.append(join_root_and_relative(root, directory) if directory else normalize_path(root))
        return values

    def videos(
        self,
        *,
        root: str,
        search: str,
        directory: str,
        filter_mode: str,
        sort_key: str,
        sort_dir: str,
    ) -> list[dict[str, object]]:
        vault = self.require_vault(root)
        rows = vault.database.videos(
            search=search,
            directory=directory,
            filter_mode=filter_mode,
            sort_key=sort_key,
            sort_dir=sort_dir,
        )
        for row in rows:
            row["relative_path"] = row["path"]
            row["path"] = join_root_and_relative(root, row["path"])
            row["directory_path"] = join_root_and_relative(root, row["directory_path"]) if row["directory_path"] else root
            row["library_root"] = root
        return rows

    def stats_for_paths(self, paths: list[str]) -> dict[str, dict[str, object]]:
        if not self._password:
            return {}
        grouped: dict[str, list[tuple[str, str]]] = {}
        for path in paths:
            normalized_path = normalize_path(path)
            root = self.matching_root(normalized_path)
            if not root:
                continue
            grouped.setdefault(root, []).append((normalized_path, relative_to_root(normalized_path, root)))

        stats: dict[str, dict[str, object]] = {}
        for root, values in grouped.items():
            vault = self.require_vault(root)
            relative_to_absolute = {relative: absolute for absolute, relative in values}
            for row in vault.database.stats_for_paths(list(relative_to_absolute)):
                relative_path = str(row["path"])
                absolute_path = relative_to_absolute.get(relative_path)
                if not absolute_path:
                    continue
                row["path"] = absolute_path
                row["library_root"] = root
                stats[absolute_path] = row
        return stats

    def matching_root(self, path: str) -> str | None:
        normalized = normalize_path(path)
        candidates = [root for root in self.config.resolved_library_roots if path_under_root(normalized, root)]
        if not candidates:
            return None
        return max(candidates, key=len)

    def require_vault(self, root: str) -> LibraryVault:
        normalized = normalize_path(root)
        if normalized not in self.config.resolved_library_roots:
            raise ValueError("未配置该视频库")
        if not self._password:
            raise PermissionError("尚未解锁视频库")
        return self._get_or_open_vault(normalized)

    def _get_or_open_vault(self, root: str) -> LibraryVault:
        normalized = normalize_path(root)
        vault = self._vaults.get(normalized)
        if vault is None:
            vault = LibraryVault(normalized)
            vault.unlock(self._password or "")
            self._vaults[normalized] = vault
        return vault

    def _record_session_to_vault(
        self,
        *,
        root: str,
        path: str,
        started_at: str,
        ended_at: str,
        watched_seconds: float,
        play_counted: bool,
        threshold_seconds: int,
        max_playtime_ms: int | None,
        last_playtime_ms: int | None,
        media_progress_seconds: float | None = None,
        duration_seconds: float | None = None,
        duration_status: str = "unknown",
        source: str = "potplayer_dpl",
        in_library: bool = False,
    ) -> None:
        vault = self.require_vault(root)
        relative_path = relative_to_root(path, root)
        absolute_path = Path(path)
        vault.database.record_session(
            path=relative_path,
            file_size=absolute_path.stat().st_size if absolute_path.exists() else None,
            modified_time=absolute_path.stat().st_mtime if absolute_path.exists() else None,
            started_at=started_at,
            ended_at=ended_at,
            watched_seconds=watched_seconds,
            play_counted=play_counted,
            threshold_seconds=threshold_seconds,
            max_playtime_ms=max_playtime_ms,
            last_playtime_ms=last_playtime_ms,
            media_progress_seconds=media_progress_seconds,
            duration_seconds=duration_seconds,
            duration_status=duration_status,
            in_library=in_library,
            source=source,
        )
        vault.mark_dirty()
        vault.flush(self._password)

    def _flush_pending_sessions(self) -> None:
        if not self._password:
            return
        pending = list(self._pending_sessions)
        self._pending_sessions.clear()
        for session in pending:
            root = self.matching_root(session.path)
            if not root:
                continue
            self._record_session_to_vault(
                root=root,
                path=session.path,
                started_at=session.started_at,
                ended_at=session.ended_at,
                watched_seconds=session.watched_seconds,
                play_counted=session.play_counted,
                threshold_seconds=session.threshold_seconds,
                max_playtime_ms=session.max_playtime_ms,
                last_playtime_ms=session.last_playtime_ms,
                media_progress_seconds=session.media_progress_seconds,
                duration_seconds=session.duration_seconds,
                duration_status=session.duration_status,
                source=session.source,
                in_library=session.in_library,
            )
