"""身体层（R3，自 SlimeRenderer.draw_body 原样搬迁）。

身体 = 单色平涂（body_fill_alpha）+ 形状感知渐变叠加：平涂保证所有状态统一
底色，渐变提供中心亮边缘透的立体感，均跟随 body path。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter

from ...behavior.body.path import build_body_path
from ..gradient import shape_gradient

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class BodyLayer:
    """球身平涂 + 形状渐变（管线固定 alpha_mul=1.0，与原 render_frame 调用一致）。"""

    name = "body"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return True

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        cfg = ctx.cfg
        alpha_mul = 1.0
        path = build_body_path(ctx)
        p.setPen(Qt.PenStyle.NoPen)
        # 1. 单色平涂底色
        r, g, b = cfg.body_fill_color
        p.setBrush(QColor(r, g, b, int(cfg.body_fill_alpha * alpha_mul)))
        p.drawPath(path)
        # 2. 形状感知渐变叠加
        qimg, x0, y0, w, h = shape_gradient(ctx, path, cfg.body_stops)  # type: ignore[arg-type]  # 动态类型（Qt/numpy 多态）
        if qimg is not None:
            p.save()
            p.setClipPath(path)
            p.setOpacity(alpha_mul)
            p.drawImage(x0, y0, qimg)
            p.restore()
