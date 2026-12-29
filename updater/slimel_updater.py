#!/usr/bin/env python3
"""Slimel 稳定更新入口。

不 import Qt；只把安装根加入 sys.path，再转给 slime.update.cli。
放在 updater/ 下，v0.1.33 不替换自身，避免“更新器更新自己”的混版本。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from slime.update.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
