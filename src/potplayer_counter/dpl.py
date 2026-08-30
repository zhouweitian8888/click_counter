from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class DplState:
    playname: str | None = None
    playtime_ms: int | None = None
    current_duration_ms: int | None = None
    loaded_at: float | None = None
    exists: bool = False


def parse_dpl(path: str) -> DplState:
    file_path = Path(path)
    if not file_path.exists():
        return DplState(exists=False)

    playname: str | None = None
    playtime_ms: int | None = None
    topindex: int | None = None
    file_entries: dict[int, str] = {}
    duration_entries: dict[int, int] = {}
    try:
        content = file_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return DplState(exists=True)

    for line in content.splitlines():
        if line.startswith("playname="):
            value = line.partition("=")[2].strip()
            playname = value or None
        elif line.startswith("playtime="):
            raw = line.partition("=")[2].strip()
            if raw.isdigit():
                playtime_ms = int(raw)
        elif line.startswith("topindex="):
            raw = line.partition("=")[2].strip()
            if raw.isdigit():
                topindex = int(raw)
        elif "*file*" in line:
            prefix, _, value = line.partition("*file*")
            if prefix.isdigit():
                file_entries[int(prefix)] = value.strip()
        elif "*duration2*" in line:
            prefix, _, value = line.partition("*duration2*")
            if prefix.isdigit() and value.strip().isdigit():
                duration_entries[int(prefix)] = int(value.strip())

    current_duration_ms: int | None = None
    if playname:
        for index, candidate in file_entries.items():
            if candidate == playname and index in duration_entries:
                current_duration_ms = duration_entries[index]
                break
    if current_duration_ms is None and topindex is not None:
        current_duration_ms = duration_entries.get(topindex + 1)
    if current_duration_ms is None and len(duration_entries) == 1:
        current_duration_ms = next(iter(duration_entries.values()))

    return DplState(
        playname=playname,
        playtime_ms=playtime_ms,
        current_duration_ms=current_duration_ms,
        loaded_at=file_path.stat().st_mtime,
        exists=True,
    )
