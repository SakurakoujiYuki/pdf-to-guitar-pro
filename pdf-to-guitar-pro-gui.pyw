"""双击启动 pdf-to-guitar-pro 图形界面（无控制台窗口）。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pdf2gp.gui import main

if __name__ == "__main__":
    raise SystemExit(main())
