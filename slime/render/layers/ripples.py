"""涟漪层（R5，自 SlimeRenderer.draw_ripples 原样搬迁）。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class RipplesLayer:
    """ctx.ripples 中的扩散圆环（宽度恒为 1 内部像素）。"""

    name = "ripples"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return True

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        cfg = ctx.cfg
        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)
        cr, cg, cb = cfg.ripple_color
        for x, y, r, a in ctx.ripples:
            pen = QPen(QColor(cr, cg, cb, int(a)))
            pen.setWidth(1)
            p.setPen(pen)
            p.drawEllipse(QPointF(x, y), r, r)
        p.restore()
