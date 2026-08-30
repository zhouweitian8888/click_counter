from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.database import Database


class VideoSortingTests(unittest.TestCase):
    def test_duration_sort_keeps_unknown_duration_last(self) -> None:
        database = Database()
        try:
            for name, duration in (
                ("short.mp4", 60.0),
                ("unknown.mp4", None),
                ("long.mp4", 600.0),
            ):
                database.upsert_video(
                    path=f"D:\\videos\\{name}",
                    file_name=name,
                    directory_path=r"D:\videos",
                    file_size=None,
                    modified_time=None,
                    duration_seconds=duration,
                    duration_status="ok" if duration is not None else "unknown",
                    in_library=True,
                )

            descending = database.videos(sort_key="duration_seconds", sort_dir="desc")
            ascending = database.videos(sort_key="duration_seconds", sort_dir="asc")

            self.assertEqual([row["file_name"] for row in descending], ["long.mp4", "short.mp4", "unknown.mp4"])
            self.assertEqual([row["file_name"] for row in ascending], ["short.mp4", "long.mp4", "unknown.mp4"])
        finally:
            database.close()


if __name__ == "__main__":
    unittest.main()
