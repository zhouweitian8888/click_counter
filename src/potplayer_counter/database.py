from __future__ import annotations

from pathlib import Path
import sqlite3
import threading

from .utils import iso_from_timestamp, utc_iso


SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL UNIQUE,
    file_name TEXT NOT NULL,
    directory_path TEXT NOT NULL,
    file_size INTEGER,
    modified_time TEXT,
    duration_seconds REAL,
    duration_status TEXT NOT NULL DEFAULT 'unknown',
    in_library INTEGER NOT NULL DEFAULT 0,
    last_indexed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watch_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    watched_seconds REAL NOT NULL,
    media_progress_seconds REAL,
    play_counted INTEGER NOT NULL,
    threshold_seconds INTEGER NOT NULL,
    max_playtime_ms INTEGER,
    last_playtime_ms INTEGER,
    completion_ratio REAL,
    source TEXT NOT NULL DEFAULT 'potplayer_dpl',
    created_at TEXT NOT NULL,
    FOREIGN KEY(video_id) REFERENCES videos(id)
);

CREATE TABLE IF NOT EXISTS video_stats (
    video_id INTEGER PRIMARY KEY,
    play_count INTEGER NOT NULL DEFAULT 0,
    total_watch_seconds REAL NOT NULL DEFAULT 0,
    total_media_progress_seconds REAL NOT NULL DEFAULT 0,
    last_watched_at TEXT,
    best_completion_ratio REAL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(video_id) REFERENCES videos(id)
);
"""


class Database:
    def __init__(self, serialized_blob: bytes | None = None) -> None:
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._conn:
            self._conn.executescript(SCHEMA)
        if serialized_blob:
            self._conn.deserialize(serialized_blob)
            self._migrate()
        else:
            self._migrate()

    @classmethod
    def from_bytes(cls, serialized_blob: bytes) -> "Database":
        return cls(serialized_blob=serialized_blob)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def serialize(self) -> bytes:
        with self._lock:
            return self._conn.serialize()

    def _execute(self, sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
        with self._lock:
            cursor = self._conn.execute(sql, params)
            self._conn.commit()
            return cursor

    def _query(self, sql: str, params: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            cursor = self._conn.execute(sql, params)
            return cursor.fetchall()

    def _migrate(self) -> None:
        with self._lock:
            watch_columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(watch_sessions)").fetchall()}
            if "media_progress_seconds" not in watch_columns:
                self._conn.execute("ALTER TABLE watch_sessions ADD COLUMN media_progress_seconds REAL")
            if "source" not in watch_columns:
                self._conn.execute("ALTER TABLE watch_sessions ADD COLUMN source TEXT NOT NULL DEFAULT 'potplayer_dpl'")

            stats_columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(video_stats)").fetchall()}
            if "total_media_progress_seconds" not in stats_columns:
                self._conn.execute(
                    "ALTER TABLE video_stats ADD COLUMN total_media_progress_seconds REAL NOT NULL DEFAULT 0"
                )
            self._conn.commit()

    def upsert_video(
        self,
        *,
        path: str,
        file_name: str,
        directory_path: str,
        file_size: int | None,
        modified_time: str | None,
        duration_seconds: float | None,
        duration_status: str,
        in_library: bool,
        last_indexed_at: str | None = None,
    ) -> int:
        now = utc_iso()
        indexed_at = last_indexed_at or now
        self._execute(
            """
            INSERT INTO videos (
                path, file_name, directory_path, file_size, modified_time,
                duration_seconds, duration_status, in_library, last_indexed_at,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                file_name=excluded.file_name,
                directory_path=excluded.directory_path,
                file_size=COALESCE(excluded.file_size, videos.file_size),
                modified_time=COALESCE(excluded.modified_time, videos.modified_time),
                duration_seconds=COALESCE(excluded.duration_seconds, videos.duration_seconds),
                duration_status=CASE
                    WHEN excluded.duration_seconds IS NOT NULL THEN excluded.duration_status
                    WHEN videos.duration_seconds IS NOT NULL THEN videos.duration_status
                    ELSE excluded.duration_status
                END,
                in_library=excluded.in_library,
                last_indexed_at=excluded.last_indexed_at,
                updated_at=excluded.updated_at
            """,
            (
                path,
                file_name,
                directory_path,
                file_size,
                modified_time,
                duration_seconds,
                duration_status,
                1 if in_library else 0,
                indexed_at,
                now,
                now,
            ),
        )
        row = self._query("SELECT id FROM videos WHERE path = ?", (path,))
        return int(row[0]["id"])

    def mark_all_library_missing(self) -> None:
        self._execute("UPDATE videos SET in_library = 0, updated_at = ?", (utc_iso(),))

    def record_session(
        self,
        *,
        path: str,
        file_size: int | None,
        modified_time: float | None,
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
        in_library: bool = False,
        source: str = "potplayer_dpl",
    ) -> None:
        normalized = Path(path)
        video_id = self.upsert_video(
            path=str(normalized),
            file_name=normalized.name,
            directory_path=str(normalized.parent),
            file_size=file_size,
            modified_time=iso_from_timestamp(modified_time) if modified_time is not None else None,
            duration_seconds=duration_seconds,
            duration_status=duration_status,
            in_library=in_library,
        )
        duration_row = self._query(
            "SELECT duration_seconds FROM videos WHERE id = ?",
            (video_id,),
        )[0]
        duration_seconds = duration_row["duration_seconds"]
        completion_ratio = None
        if duration_seconds and max_playtime_ms is not None:
            completion_ratio = max(0.0, min(1.0, (max_playtime_ms / 1000.0) / duration_seconds))

        self._execute(
            """
            INSERT INTO watch_sessions (
                video_id, start_time, end_time, watched_seconds, media_progress_seconds, play_counted,
                threshold_seconds, max_playtime_ms, last_playtime_ms,
                completion_ratio, source, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                video_id,
                started_at,
                ended_at,
                round(watched_seconds, 3),
                round(media_progress_seconds, 3) if media_progress_seconds is not None else None,
                1 if play_counted else 0,
                threshold_seconds,
                max_playtime_ms,
                last_playtime_ms,
                completion_ratio,
                source,
                utc_iso(),
            ),
        )
        self.refresh_video_stats(video_id)

    def refresh_video_stats(self, video_id: int) -> None:
        updated_at = utc_iso()
        self._execute(
            """
            INSERT INTO video_stats (
                video_id, play_count, total_watch_seconds, total_media_progress_seconds,
                last_watched_at, best_completion_ratio, updated_at
            )
            SELECT
                ?,
                COALESCE(SUM(CASE WHEN play_counted = 1 THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(watched_seconds), 0),
                COALESCE(SUM(media_progress_seconds), 0),
                MAX(end_time),
                MAX(completion_ratio),
                ?
            FROM watch_sessions
            WHERE video_id = ?
            ON CONFLICT(video_id) DO UPDATE SET
                play_count = excluded.play_count,
                total_watch_seconds = excluded.total_watch_seconds,
                total_media_progress_seconds = excluded.total_media_progress_seconds,
                last_watched_at = excluded.last_watched_at,
                best_completion_ratio = excluded.best_completion_ratio,
                updated_at = excluded.updated_at
            """,
            (video_id, updated_at, video_id),
        )

    def summary(self) -> dict[str, object]:
        row = self._query(
            """
            SELECT
                COUNT(*) AS known_videos,
                SUM(CASE WHEN in_library = 1 THEN 1 ELSE 0 END) AS library_videos,
                SUM(CASE WHEN in_library = 1 AND COALESCE(s.play_count, 0) = 0 THEN 1 ELSE 0 END) AS unwatched_library_videos,
                SUM(CASE WHEN COALESCE(s.play_count, 0) > 0 THEN 1 ELSE 0 END) AS watched_videos,
                COALESCE(SUM(s.play_count), 0) AS total_play_count,
                COALESCE(SUM(s.total_watch_seconds), 0) AS total_watch_seconds,
                COALESCE(SUM(s.total_media_progress_seconds), 0) AS total_media_progress_seconds
            FROM videos v
            LEFT JOIN video_stats s ON s.video_id = v.id
            """
        )[0]
        return {
            "known_videos": int(row["known_videos"] or 0),
            "library_videos": int(row["library_videos"] or 0),
            "unwatched_library_videos": int(row["unwatched_library_videos"] or 0),
            "watched_videos": int(row["watched_videos"] or 0),
            "total_play_count": int(row["total_play_count"] or 0),
            "total_watch_seconds": float(row["total_watch_seconds"] or 0),
            "total_media_progress_seconds": float(row["total_media_progress_seconds"] or 0),
        }

    def list_directories(self) -> list[str]:
        rows = self._query(
            """
            SELECT DISTINCT directory_path
            FROM videos
            WHERE in_library = 1 OR id IN (SELECT video_id FROM video_stats WHERE play_count > 0)
            ORDER BY directory_path COLLATE NOCASE
            """
        )
        return [str(row["directory_path"]) for row in rows]

    def stats_for_paths(self, paths: list[str]) -> list[dict[str, object]]:
        if not paths:
            return []
        placeholders = ", ".join("?" for _ in paths)
        rows = self._query(
            f"""
            SELECT
                v.path,
                v.duration_seconds,
                COALESCE(s.play_count, 0) AS play_count,
                COALESCE(s.total_watch_seconds, 0) AS total_watch_seconds,
                COALESCE(s.total_media_progress_seconds, 0) AS total_media_progress_seconds,
                s.best_completion_ratio,
                s.last_watched_at
            FROM videos v
            LEFT JOIN video_stats s ON s.video_id = v.id
            WHERE v.path IN ({placeholders})
            """,
            tuple(paths),
        )
        return [dict(row) for row in rows]

    def videos(
        self,
        *,
        search: str = "",
        directory: str = "",
        filter_mode: str = "all",
        sort_key: str = "last_watched_at",
        sort_dir: str = "desc",
    ) -> list[dict[str, object]]:
        allowed_sorts = {
            "file_name": "v.file_name",
            "path": "v.path",
            "play_count": "COALESCE(s.play_count, 0)",
            "watch_seconds": "COALESCE(s.total_watch_seconds, 0)",
            "media_progress_seconds": "COALESCE(s.total_media_progress_seconds, 0)",
            "completion": "COALESCE(s.best_completion_ratio, 0)",
            "last_watched_at": "COALESCE(s.last_watched_at, '')",
        }
        order_sql = allowed_sorts.get(sort_key, "COALESCE(s.last_watched_at, '')")
        direction = "ASC" if sort_dir.lower() == "asc" else "DESC"
        if sort_key == "duration_seconds":
            order_clause = f"v.duration_seconds IS NULL ASC, v.duration_seconds {direction}, v.file_name ASC"
        else:
            order_clause = f"{order_sql} {direction}, v.file_name ASC"

        where_parts = [
            "(v.in_library = 1 OR COALESCE(s.play_count, 0) > 0)"
        ]
        params: list[object] = []

        if search:
            where_parts.append("(v.file_name LIKE ? OR v.path LIKE ?)")
            needle = f"%{search}%"
            params.extend([needle, needle])

        if directory:
            where_parts.append("v.directory_path = ?")
            params.append(directory)

        if filter_mode == "most_watched":
            where_parts.append("COALESCE(s.play_count, 0) >= 2")
        elif filter_mode == "least_watched":
            where_parts.append("COALESCE(s.play_count, 0) <= 1")
        elif filter_mode == "unwatched":
            where_parts.append("v.in_library = 1 AND COALESCE(s.play_count, 0) = 0")
        elif filter_mode == "watched_once":
            where_parts.append("COALESCE(s.play_count, 0) = 1")
        elif filter_mode == "high_completion":
            where_parts.append("COALESCE(s.best_completion_ratio, 0) >= 0.8")
        elif filter_mode == "low_completion":
            where_parts.append("COALESCE(s.best_completion_ratio, 0) > 0 AND COALESCE(s.best_completion_ratio, 0) < 0.3")

        sql = f"""
            SELECT
                v.id,
                v.path,
                v.file_name,
                v.directory_path,
                v.file_size,
                v.modified_time,
                v.duration_seconds,
                v.duration_status,
                v.in_library,
                COALESCE(s.play_count, 0) AS play_count,
                COALESCE(s.total_watch_seconds, 0) AS total_watch_seconds,
                COALESCE(s.total_media_progress_seconds, 0) AS total_media_progress_seconds,
                s.last_watched_at,
                s.best_completion_ratio
            FROM videos v
            LEFT JOIN video_stats s ON s.video_id = v.id
            WHERE {" AND ".join(where_parts)}
            ORDER BY {order_clause}
        """
        rows = self._query(sql, tuple(params))
        return [dict(row) for row in rows]
