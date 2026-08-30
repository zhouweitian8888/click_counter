from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re


SUBTITLE_EXTENSIONS = [".srt", ".vtt", ".ass", ".ssa"]
TRANSLATED_SUBTITLE_SUFFIXES = [".zh.srt", ".zh-CN.srt", ".zh_cn.srt"]


@dataclass(slots=True)
class SubtitleCue:
    start_ms: int
    end_ms: int
    text: str


def find_sidecar_subtitle(video_path: str) -> Path | None:
    translated = find_translated_sidecar_subtitle(video_path)
    if translated:
        return translated
    return find_source_sidecar_subtitle(video_path)


def find_translated_sidecar_subtitle(video_path: str) -> Path | None:
    path = Path(video_path)
    for suffix in TRANSLATED_SUBTITLE_SUFFIXES:
        candidate = path.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return None


def find_source_sidecar_subtitle(video_path: str) -> Path | None:
    path = Path(video_path)
    for suffix in SUBTITLE_EXTENSIONS:
        candidate = path.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return None


def load_subtitle_file(path: str | Path) -> list[SubtitleCue]:
    subtitle_path = Path(path)
    text = _read_text(subtitle_path)
    suffix = subtitle_path.suffix.lower()
    if suffix in {".ass", ".ssa"}:
        return _parse_ass(text)
    return _parse_srt_or_vtt(text)


def cue_at(cues: list[SubtitleCue], position_ms: int) -> SubtitleCue | None:
    for cue in cues:
        if cue.start_ms <= position_ms <= cue.end_ms:
            return cue
        if cue.start_ms > position_ms:
            return None
    return None


def _read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _parse_srt_or_vtt(text: str) -> list[SubtitleCue]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", normalized)
    cues: list[SubtitleCue] = []
    for block in blocks:
        lines = [line.strip("\ufeff") for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        if lines[0].upper().startswith("WEBVTT"):
            continue
        if "-->" not in lines[0] and len(lines) > 1:
            lines = lines[1:]
        if not lines or "-->" not in lines[0]:
            continue
        start_raw, end_raw = [part.strip() for part in lines[0].split("-->", 1)]
        start_ms = _parse_timestamp_ms(start_raw.split()[0])
        end_ms = _parse_timestamp_ms(end_raw.split()[0])
        if start_ms is None or end_ms is None or end_ms <= start_ms:
            continue
        body = "\n".join(_clean_subtitle_text(line) for line in lines[1:]).strip()
        if body:
            cues.append(SubtitleCue(start_ms=start_ms, end_ms=end_ms, text=body))
    return sorted(cues, key=lambda cue: cue.start_ms)


def _parse_ass(text: str) -> list[SubtitleCue]:
    cues: list[SubtitleCue] = []
    fields: list[str] = []
    in_events = False
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        if line.lower() == "[events]":
            in_events = True
            continue
        if line.startswith("[") and line.endswith("]"):
            in_events = False
            continue
        if not in_events:
            continue
        if line.lower().startswith("format:"):
            fields = [item.strip().lower() for item in line.split(":", 1)[1].split(",")]
            continue
        if not line.lower().startswith("dialogue:") or not fields:
            continue
        payload = line.split(":", 1)[1].lstrip()
        parts = payload.split(",", max(0, len(fields) - 1))
        if len(parts) < len(fields):
            continue
        row = {field: parts[index].strip() for index, field in enumerate(fields)}
        start_ms = _parse_timestamp_ms(row.get("start", ""))
        end_ms = _parse_timestamp_ms(row.get("end", ""))
        text_value = row.get("text", "")
        if start_ms is None or end_ms is None or end_ms <= start_ms:
            continue
        body = _clean_subtitle_text(text_value.replace(r"\N", "\n").replace(r"\n", "\n")).strip()
        if body:
            cues.append(SubtitleCue(start_ms=start_ms, end_ms=end_ms, text=body))
    return sorted(cues, key=lambda cue: cue.start_ms)


def _parse_timestamp_ms(value: str) -> int | None:
    cleaned = value.strip().replace(",", ".")
    match = re.match(r"(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:\.(\d{1,3}))?$", cleaned)
    if not match:
        return None
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    milliseconds = int((match.group(4) or "0").ljust(3, "0")[:3])
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + milliseconds


def _clean_subtitle_text(value: str) -> str:
    cleaned = re.sub(r"\{.*?\}", "", value)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    return cleaned.replace("\\h", " ").strip()
