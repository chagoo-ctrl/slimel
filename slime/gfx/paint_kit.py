"""绘制三件套（Layer0，只依赖 QtGui）。

F5 收敛 menu.draw_text 与 form_view._draw_text 重复的文字渲染惯用法：
固定按「投影 → 描边 → 填充」顺序画一条 QPainterPath，保证两处面板文字
视觉与叠层顺序完全一致，新增面板/图元文字时直接复用。
"""
from __future__ import annotations

from typing import Optional, Tuple

from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen


def paint_text_triplet(painter: QPainter, path: QPainterPath,
                       fill_color: QColor, *,
                       stroke_pen: Optional[QPen] = None,
                       shadow_color: Optional[QColor] = None,
                       shadow_offset: Tuple[float, float] = (0.0, 0.0)) -> None:
    """按 投影 → 描边 → 填充 的固定顺序绘制一条文字路径。

    - ``shadow_color`` 非空时，先在 ``shadow_offset`` 平移处叠一层投影填充；
    - ``stroke_pen`` 非空时，沿路径描边（圆角笔，任意背景上保证可读）；
    - 最后用 ``fill_color`` 填充文字本体。
    任一层为 None 即跳过，调用方按主题开关决定。
    """
    if shadow_color is not None:
        painter.fillPath(path.translated(shadow_offset[0], shadow_offset[1]),
                         shadow_color)
    if stroke_pen is not None:
        painter.strokePath(path, stroke_pen)
    painter.fillPath(path, fill_color)
