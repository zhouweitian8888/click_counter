from __future__ import annotations

from dataclasses import dataclass
import threading
import time

from .config import AppConfig
from .dpl import parse_dpl
from .store import LibraryStoreCollection
from .utils import utc_iso


@dataclass(slots=True)
class ActiveSession:
    path: str
    started_at_monotonic: float
    started_at_iso: str
    last_observed_at: float
    last_progress_at: float
    last_playtime_ms: int | None
    max_playtime_ms: int | None
    current_duration_ms: int | None
    duration_cap_reached_at: float | None = None
    watched_seconds: float = 0.0


class PotPlayerMonitor(threading.Thread):
    def __init__(self, store: LibraryStoreCollection, config: AppConfig) -> None:
        super().__init__(name="potplayer-monitor", daemon=True)
        self.store = store
        self.config = config
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._active_session: ActiveSession | None = None
        self._awaiting_path_change: str | None = None
        self._last_state: dict[str, object] = {
            "current_path": None,
            "current_playtime_ms": None,
            "watched_seconds": 0.0,
            "updated_at": None,
        }

    def update_config(self, config: AppConfig) -> None:
        with self._lock:
            self.config = config

    def stop(self) -> None:
        self._stop_event.set()

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            data = dict(self._last_state)
            session = self._active_session
            if session:
                data["current_path"] = session.path
                data["current_playtime_ms"] = session.last_playtime_ms
                data["watched_seconds"] = round(session.watched_seconds, 2)
            return data

    def run(self) -> None:
        while not self._stop_event.is_set():
            self._tick()
            self._stop_event.wait(self.config.poll_interval_seconds)
        self._finalize_session("shutdown")

    def _tick(self) -> None:
        config = self.config
        now = time.monotonic()
        dpl_state = parse_dpl(config.resolved_dpl_path)
        playname = dpl_state.playname
        playtime_ms = dpl_state.playtime_ms
        current_duration_ms = dpl_state.current_duration_ms

        with self._lock:
            if self._awaiting_path_change and playname != self._awaiting_path_change:
                self._awaiting_path_change = None

            session = self._active_session
            if playname and session and session.path != playname:
                self._finalize_session("file_switched")
                session = self._active_session

            if playname and not session and playname != self._awaiting_path_change:
                self._active_session = ActiveSession(
                    path=playname,
                    started_at_monotonic=now,
                    started_at_iso=utc_iso(),
                    last_observed_at=now,
                    last_progress_at=now,
                    last_playtime_ms=playtime_ms,
                    max_playtime_ms=playtime_ms,
                    current_duration_ms=current_duration_ms,
                )
                self._last_state.update(
                    {
                        "current_path": playname,
                        "current_playtime_ms": playtime_ms,
                        "watched_seconds": 0.0,
                        "updated_at": utc_iso(),
                    }
                )
                return

            session = self._active_session
            if not session:
                return

            elapsed = max(0.0, now - session.last_observed_at)
            progress_changed = playtime_ms is not None and playtime_ms != session.last_playtime_ms
            if progress_changed:
                session.watched_seconds += min(elapsed, float(config.idle_timeout_seconds))
                session.last_progress_at = now
                session.last_playtime_ms = playtime_ms
                if session.max_playtime_ms is None or (playtime_ms is not None and playtime_ms > session.max_playtime_ms):
                    session.max_playtime_ms = playtime_ms

            if playtime_ms is None and session.last_playtime_ms is None and playname == session.path:
                self._accumulate_without_playtime_signal(session, elapsed, now)

            if current_duration_ms is not None:
                session.current_duration_ms = current_duration_ms
            session.last_observed_at = now
            self._last_state.update(
                {
                    "current_path": session.path,
                    "current_playtime_ms": playtime_ms,
                    "watched_seconds": round(session.watched_seconds, 2),
                    "updated_at": utc_iso(),
                }
            )

            idle_for = now - session.last_progress_at
            missing_current_file = bool(session.path and playname and session.path != playname)
            near_end = self._is_near_media_end(session)
            file_disappeared = not playname and (
                idle_for >= config.idle_timeout_seconds or near_end
            )
            ended_and_settled = near_end and idle_for >= max(1.0, min(float(config.poll_interval_seconds) + 0.5, 3.0))
            fallback_completed = self._fallback_completion_settled(session, now)
            if missing_current_file or file_disappeared or ended_and_settled or fallback_completed or idle_for >= config.idle_timeout_seconds:
                self._finalize_session("fallback_completed" if fallback_completed else "idle_or_signal_lost")

    def _finalize_session(self, reason: str) -> None:
        session = self._active_session
        if not session:
            return
        _ = reason
        self._active_session = None
        if reason == "fallback_completed":
            self._awaiting_path_change = session.path
        watched_seconds = round(session.watched_seconds, 3)
        if watched_seconds <= 0:
            self._last_state.update(
                {
                    "current_path": None,
                    "current_playtime_ms": None,
                    "watched_seconds": 0.0,
                    "updated_at": utc_iso(),
                }
            )
            return

        threshold = self.config.watch_threshold_seconds
        short_video_completed = self._short_video_completed(session, threshold)
        self.store.record_session(
            path=session.path,
            started_at=session.started_at_iso,
            ended_at=utc_iso(),
            watched_seconds=watched_seconds,
            play_counted=watched_seconds >= threshold or short_video_completed,
            threshold_seconds=threshold,
            max_playtime_ms=session.max_playtime_ms,
            last_playtime_ms=session.last_playtime_ms,
        )
        self._last_state.update(
            {
                "current_path": None,
                "current_playtime_ms": None,
                "watched_seconds": 0.0,
                "updated_at": utc_iso(),
            }
        )

    @staticmethod
    def _is_near_media_end(session: ActiveSession) -> bool:
        if session.current_duration_ms is None or session.max_playtime_ms is None:
            return False
        end_margin_ms = min(2000, max(800, int(session.current_duration_ms * 0.08)))
        return session.max_playtime_ms >= max(0, session.current_duration_ms - end_margin_ms)

    @staticmethod
    def _short_video_completed(session: ActiveSession, threshold_seconds: int) -> bool:
        if session.current_duration_ms is None:
            return False
        if session.current_duration_ms > threshold_seconds * 1000:
            return False
        if session.max_playtime_ms is not None:
            completion_ratio = session.max_playtime_ms / max(1, session.current_duration_ms)
        else:
            completion_ratio = session.watched_seconds / max(0.1, session.current_duration_ms / 1000.0)
        return completion_ratio >= 0.85

    @staticmethod
    def _accumulate_without_playtime_signal(session: ActiveSession, elapsed: float, now: float) -> None:
        increment = max(0.0, elapsed)
        if session.current_duration_ms is not None:
            cap_seconds = max(0.5, session.current_duration_ms / 1000.0)
            remaining = max(0.0, cap_seconds - session.watched_seconds)
            increment = min(increment, remaining)
        if increment > 0:
            session.watched_seconds += increment
            session.last_progress_at = now
        if session.current_duration_ms is not None:
            cap_seconds = max(0.5, session.current_duration_ms / 1000.0)
            if session.watched_seconds >= cap_seconds and session.duration_cap_reached_at is None:
                session.duration_cap_reached_at = now

    def _fallback_completion_settled(self, session: ActiveSession, now: float) -> bool:
        if session.last_playtime_ms is not None:
            return False
        if session.duration_cap_reached_at is None:
            return False
        settle_window = max(1.0, min(float(self.config.poll_interval_seconds) + 0.5, 3.0))
        return now - session.duration_cap_reached_at >= settle_window
