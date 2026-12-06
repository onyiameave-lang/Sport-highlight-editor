"""Baseball channel launcher. Pass a YouTube URL and optional pipeline flags."""
import runpy
import sys
from pathlib import Path

engine = Path(__file__).with_name("sports_highlights.py")
sys.argv = [str(engine), "--sport", "baseball", "--selection-mode", "combined", "--channel-name", "Baseball Highlights", *sys.argv[1:]]
runpy.run_path(str(engine), run_name="__main__")
