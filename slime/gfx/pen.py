"""颜色 / 画笔工厂（Layer0，只依赖 QtGui）。

F4 收敛历史重复：menu 描边、renderer 的 refract/glass_edge 各自手写
``QColor(r,g,b,a)`` 与 ``setJoinStyle(RoundJoin)/setCapStyle(RoundCap)``。
统一为无状态小工厂，调用方不再重复样板、也不会漏掉圆角笔帽。
"""

from __future__ import annotations

from typing import Tuple, Union

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen

RGBLike = Union[QColor, Tuple[int, int, int], Tuple[int, int, int, int]]


def with_alpha(color: RGBLike, alpha: int) -> QColor:
    """返回 alpha 被显式设置为 ``alpha``（0-255，自动钳制）的 QColor。

    接受 QColor 或 ``(r,g,b)`` / ``(r,g,b,a)`` 元组；不修改入参颜色。
    """
    a = max(0, min(255, int(alpha)))
    if isinstance(color, QColor):
        out = QColor(color)
        out.setAlpha(a)
        return out
    r, g, b = color[0], color[1], color[2]
    return QColor(int(r), int(g), int(b), a)


def rounded_pen(color: RGBLike, width: float, alpha: "int | None" = None) -> QPen:
    """构造 RoundJoin + RoundCap 的描边笔（玻璃/文字描边统一审美）。

    ``color`` 可为 QColor 或 rgb 元组；给 ``alpha`` 时覆盖颜色自身 alpha。
    宽度走 ``setWidthF`` 以支持浮点线宽。
    """
    pen_color = (
        color
        if isinstance(color, QColor)
        else QColor(int(color[0]), int(color[1]), int(color[2]), int(color[3]) if len(color) > 3 else 255)
    )
    if alpha is not None:
        pen_color = with_alpha(pen_color, alpha)
    pen = QPen(pen_color)
    pen.setWidthF(float(width))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen
