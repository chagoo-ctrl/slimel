"""伪折射层（R4，自 SlimeRenderer.draw_refraction 原样搬迁）。

轮廓内侧亮带：粗白描边，clip 后只剩内侧一半（玻璃边缘聚光）。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter

from ...behavior.body.path import build_body_path
from ...gfx.pen import rounded_pen

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class RefractionLayer:
    """轮廓内侧白色亮带。"""

    name = "refraction"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return True

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        cfg = ctx.cfg
        path = build_body_path(ctx)
        p.save()
        p.setClipPath(path)
        pen = rounded_pen((255, 255, 255), cfg.refract_rim_width,
                          cfg.refract_rim_alpha)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.restore()
