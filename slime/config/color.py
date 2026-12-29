"""QColor 与可序列化元组互转（config 子包，阶段五自原 config.py 拆出）。"""

from __future__ import annotations

from typing import Sequence, Tuple

from PySide6.QtGui import QColor


def qcolor_to_tuple(c: QColor) -> Tuple[int, int, int, int]:
    """QColor → (r, g, b, a) 元组，用于 JSON 序列化。"""
    return (c.red(), c.green(), c.blue(), c.alpha())


def qcolor_from_tuple(t: Sequence[int]) -> QColor:
    """(r, g, b) 或 (r, g, b, a) 元组 → QColor，用于反序列化。"""
    if len(t) == 4:
        return QColor(t[0], t[1], t[2], t[3])
    return QColor(t[0], t[1], t[2])
