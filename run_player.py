from pathlib import Path
import sys
import traceback


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.player_app import main


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:  # noqa: BLE001
        log_dir = ROOT / "data" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        details = traceback.format_exc()
        (log_dir / "player_error.log").write_text(details, encoding="utf-8")
        print(details, file=sys.stderr)
        try:
            input("播放器启动失败，错误已写入 data\\logs\\player_error.log。按 Enter 退出...")
        except EOFError:
            pass
        raise SystemExit(1)
