from __future__ import annotations

from dataclasses import dataclass
import time

from .utils import utc_iso


@dataclass(slots=True)
class PlayerSessionRecord:
    path: str
    started_at: str
    ended_at: str
    watched_seconds: float
    media_progress_seconds: float
    max_playtime_ms: int | None
    last_playtime_ms: int | None
    duration_seconds: float | None


@dataclass(slots=True)
class _ActivePlayerSession:
    path: str
    started_at_iso: str
    last_observed_at: float
    last_position_ms: int | None
    max_position_ms: int | None
    duration_ms: int | None
    was_playing: bool
    playback_rate: float
    watched_seconds: float = 0.0
    media_progress_seconds: float = 0.0


class PlayerSessionTracker:
    def __init__(self) -> None:
        self._active: _ActivePlayerSession | None = None

    @property
    def active_path(self) -> str | None:
        return self._active.path if self._active else None

    def begin(
        self,
        *,
        path: str,
        position_ms: int | None = None,
        duration_ms: int | None = None,
        is_playing: bool = False,
        playback_rate: float = 1.0,
        now: float | None = None,
        started_at: str | None = None,
    ) -> None:
        observed_at = time.monotonic() if now is None else now
        position = self._clean_ms(position_ms)
        self._active = _ActivePlayerSession(
            path=path,
            started_at_iso=started_at or utc_iso(),
            last_observed_at=observed_at,
            last_position_ms=position,
            max_position_ms=position,
            duration_ms=self._clean_ms(duration_ms),
            was_playing=is_playing,
            playback_rate=max(0.1, float(playback_rate)),
        )

    def observe(
        self,
        *,
        position_ms: int | None,
        duration_ms: int | None = None,
        is_playing: bool,
        playback_rate: float = 1.0,
        now: float | None = None,
    ) -> None:
        session = self._active
        if not session:
            return

        observed_at = time.monotonic() if now is None else now
        elapsed = max(0.0, observed_at - session.last_observed_at)
        position = self._clean_ms(position_ms)
        rate = max(0.1, float(playback_rate))

        if session.was_playing and elapsed > 0:
            session.watched_seconds += elapsed
            progress_delta = self._progress_delta(session.last_position_ms, position, elapsed, session.playback_rate)
            if progress_delta > 0:
                session.media_progress_seconds += progress_delta / 1000.0

        if duration_ms is not None:
            session.duration_ms = self._clean_ms(duration_ms)
        if position is not None:
            session.last_position_ms = position
            if session.max_position_ms is None or position > session.max_position_ms:
                session.max_position_ms = position

        session.last_observed_at = observed_at
        session.was_playing = is_playing
        session.playback_rate = rate

    def finish(
        self,
        *,
        position_ms: int | None = None,
        duration_ms: int | None = None,
        is_playing: bool = False,
        playback_rate: float = 1.0,
        now: float | None = None,
        ended_at: str | None = None,
    ) -> PlayerSessionRecord | None:
        session = self._active
        if not session:
            return None
        self.observe(
            position_ms=position_ms if position_ms is not None else session.last_position_ms,
            duration_ms=duration_ms if duration_ms is not None else session.duration_ms,
            is_playing=is_playing,
            playback_rate=playback_rate,
            now=now,
        )
        session = self._active
        self._active = None
        if not session:
            return None
        if session.watched_seconds <= 0 and session.media_progress_seconds <= 0:
            return None
        return PlayerSessionRecord(
            path=session.path,
            started_at=session.started_at_iso,
            ended_at=ended_at or utc_iso(),
            watched_seconds=round(session.watched_seconds, 3),
            media_progress_seconds=round(session.media_progress_seconds, 3),
            max_playtime_ms=session.max_position_ms,
            last_playtime_ms=session.last_position_ms,
            duration_seconds=(session.duration_ms / 1000.0) if session.duration_ms else None,
        )

    @staticmethod
    def _clean_ms(value: int | None) -> int | None:
        if value is None:
            return None
        return max(0, int(value))

    @staticmethod
    def _progress_delta(previous_ms: int | None, current_ms: int | None, elapsed_seconds: float, playback_rate: float) -> int:
        if previous_ms is None or current_ms is None:
            return 0
        delta = current_ms - previous_ms
        if delta <= 0:
            return 0
        max_expected_delta = max(2000.0, elapsed_seconds * max(0.1, playback_rate) * 1750.0 + 750.0)
        if delta > max_expected_delta:
            return 0
        return delta
