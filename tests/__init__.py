"""SnowNow の試験。SnowNow フォルダで  python -m unittest  と打つと、全部の試験が動く。

通信は、この PC の中だけ（気象庁や kintone には、つながない）。
"""
import sys
from pathlib import Path

# backend フォルダの中のファイル（app.py など）を、試験から import できるようにする
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
