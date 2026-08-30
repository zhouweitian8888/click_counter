from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import random
from typing import Callable


SORT_MANUAL = "manual"
SORT_NAME = "name"
SORT_DOWNLOAD_TIME = "download_time"
SORT_DURATION = "duration"
SORT_PLAY_COUNT = "play_count"
SORT_WATCH_SECONDS = "watch_seconds"
SORT_MEDIA_PROGRESS_SECONDS = "media_progress_seconds"
SORT_COMPLETION = "completion"
SORT_LAST_WATCHED_AT = "last_watched_at"

STAT_SORT_FIELDS = {
    SORT_PLAY_COUNT: "play_count",
    SORT_WATCH_SECONDS: "total_watch_seconds",
    SORT_MEDIA_PROGRESS_SECONDS: "total_media_progress_seconds",
    SORT_COMPLETION: "best_completion_ratio",
    SORT_LAST_WATCHED_AT: "last_watched_at",
}

SORT_MODES = {
    SORT_MANUAL,
    SORT_NAME,
    SORT_DOWNLOAD_TIME,
    SORT_DURATION,
    SORT_PLAY_COUNT,
    SORT_WATCH_SECONDS,
    SORT_MEDIA_PROGRESS_SECONDS,
    SORT_COMPLETION,
    SORT_LAST_WATCHED_AT,
}

PLAYBACK_MODES = {
    "sequence": "顺序播放",
    "repeat_one": "单个循环",
    "repeat_all": "列表循环",
    "shuffle": "随机播放",
}


@dataclass(slots=True)
class ShuffleQueue:
    signature: tuple[str, ...] = ()
    queue: list[str] = field(default_factory=list)
    history: list[str] = field(default_factory=list)

    def clear(self) -> None:
        self.signature = ()
        self.queue = []
        self.history = []

    def remember(self, path: str) -> None:
        if path and (not self.history or self.history[-1] != path):
            self.history.append(path)

    def previous_path(self, candidates: list[str]) -> str | None:
        candidate_set = set(candidates)
        while self.history:
            path = self.history.pop()
            if path in candidate_set:
                return path
        return None

    def next_path(
        self,
        candidates: list[str],
        current_path: str,
        *,
        shuffle: Callable[[list[str]], None] = random.shuffle,
    ) -> str | None:
        normalized_candidates = [str(path) for path in candidates if path]
        if not normalized_candidates:
            self.clear()
            return None
        signature = tuple(normalized_candidates)
        if signature != self.signature:
            self.signature = signature
            self.queue = []
        self.queue = [path for path in self.queue if path in normalized_candidates and path != current_path]
        if not self.queue:
            self.queue = [path for path in normalized_candidates if path != current_path]
            if not self.queue:
                self.queue = list(normalized_candidates)
            shuffle(self.queue)
        return self.queue.pop(0)


def playlist_item_matches(path: str, keyword: str) -> bool:
    needle = keyword.strip().lower()
    if not needle:
        return True
    haystack = f"{Path(path).name}\n{path}".lower()
    return needle in haystack


def sort_playlist_paths(
    paths: list[str],
    mode: str,
    *,
    get_file_timestamp: Callable[[str], float],
    get_duration: Callable[[str], float | None],
    get_stats: Callable[[str], dict[str, object]] = lambda _path: {},
) -> list[str]:
    ordered = list(paths)
    if mode == SORT_NAME:
        ordered.sort(key=lambda path: (Path(path).name.lower(), path.lower()))
    elif mode == SORT_DOWNLOAD_TIME:
        ordered.sort(key=lambda path: (-get_file_timestamp(path), Path(path).name.lower(), path.lower()))
    elif mode == SORT_DURATION:
        ordered.sort(key=lambda path: _duration_sort_key(path, get_duration))
    elif mode in STAT_SORT_FIELDS:
        _sort_by_stat_desc(ordered, STAT_SORT_FIELDS[mode], get_stats)
    return ordered


def _duration_sort_key(path: str, get_duration: Callable[[str], float | None]) -> tuple[bool, float, str, str]:
    duration = get_duration(path)
    if duration is None:
        return (True, 0.0, Path(path).name.lower(), path.lower())
    return (False, -duration, Path(path).name.lower(), path.lower())


def _sort_by_stat_desc(
    paths: list[str],
    field: str,
    get_stats: Callable[[str], dict[str, object]],
) -> None:
    paths.sort(key=lambda path: (Path(path).name.lower(), path.lower()))
    if field == "last_watched_at":
        paths.sort(key=lambda path: str(get_stats(path).get(field) or ""), reverse=True)
        return
    paths.sort(key=lambda path: _numeric_stat(get_stats(path), field), reverse=True)


def _numeric_stat(stats: dict[str, object], field: str) -> float:
    value = stats.get(field)
    if value is None:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
