from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.dpl import parse_dpl


class DplParserTests(unittest.TestCase):
    def test_parse_dpl_extracts_playname_and_playtime(self) -> None:
        with self.subTest("read current play state"):
            from tempfile import TemporaryDirectory

            with TemporaryDirectory() as temp_dir:
                dpl = Path(temp_dir) / "PotPlayerMini.dpl"
                dpl.write_text(
                    "DAUMPLAYLIST\nplayname=D:\\Movies\\demo.mp4\nplaytime=45000\n",
                    encoding="utf-8",
                )
                state = parse_dpl(str(dpl))
                self.assertTrue(state.exists)
                self.assertEqual(state.playname, r"D:\Movies\demo.mp4")
                self.assertEqual(state.playtime_ms, 45000)

    def test_parse_dpl_extracts_current_duration(self) -> None:
        with self.subTest("read current duration from playlist item"):
            from tempfile import TemporaryDirectory

            with TemporaryDirectory() as temp_dir:
                dpl = Path(temp_dir) / "PotPlayerMini.dpl"
                dpl.write_text(
                    "\n".join(
                        [
                            "DAUMPLAYLIST",
                            "playname=D:\\Movies\\short.mp4",
                            "topindex=0",
                            "1*file*D:\\Movies\\short.mp4",
                            "1*duration2*11749",
                        ]
                    ),
                    encoding="utf-8",
                )
                state = parse_dpl(str(dpl))
                self.assertEqual(state.current_duration_ms, 11749)


if __name__ == "__main__":
    unittest.main()
