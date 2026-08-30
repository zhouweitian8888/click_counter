from pathlib import Path
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.database import Database


class DatabaseMigrationTests(unittest.TestCase):
    def test_old_schema_migrates_and_keeps_existing_stats(self) -> None:
        old = sqlite3.connect(":memory:")
        old.executescript(
            """
            CREATE TABLE videos (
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
            CREATE TABLE watch_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id INTEGER NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                watched_seconds REAL NOT NULL,
                play_counted INTEGER NOT NULL,
                threshold_seconds INTEGER NOT NULL,
                max_playtime_ms INTEGER,
                last_playtime_ms INTEGER,
                completion_ratio REAL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE video_stats (
                video_id INTEGER PRIMARY KEY,
                play_count INTEGER NOT NULL DEFAULT 0,
                total_watch_seconds REAL NOT NULL DEFAULT 0,
                last_watched_at TEXT,
                best_completion_ratio REAL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO videos (
                id, path, file_name, directory_path, duration_seconds,
                duration_status, in_library, created_at, updated_at
            )
            VALUES (1, 'old.mp4', 'old.mp4', '', 10, 'ok', 1, 'a', 'a');
            INSERT INTO watch_sessions (
                video_id, start_time, end_time, watched_seconds, play_counted,
                threshold_seconds, max_playtime_ms, last_playtime_ms,
                completion_ratio, created_at
            )
            VALUES (1, 'a', 'b', 5, 1, 2, 5000, 5000, 0.5, 'b');
            INSERT INTO video_stats (
                video_id, play_count, total_watch_seconds, last_watched_at,
                best_completion_ratio, updated_at
            )
            VALUES (1, 1, 5, 'b', 0.5, 'b');
            """
        )
        old.commit()

        db = Database.from_bytes(old.serialize())
        db.record_session(
            path="new.mp4",
            file_size=100,
            modified_time=None,
            started_at="c",
            ended_at="d",
            watched_seconds=3,
            play_counted=True,
            threshold_seconds=2,
            max_playtime_ms=3000,
            last_playtime_ms=3000,
            media_progress_seconds=6,
            duration_seconds=6,
            duration_status="ok",
            in_library=True,
            source="self_player",
        )

        summary = db.summary()
        self.assertEqual(summary["total_play_count"], 2)
        self.assertEqual(summary["total_watch_seconds"], 8)
        self.assertEqual(summary["total_media_progress_seconds"], 6)


if __name__ == "__main__":
    unittest.main()
