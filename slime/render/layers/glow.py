"""辉光层（R3，自 SlimeRenderer.draw_glow 原样搬迁）。

辉光沿 body path 形状发光：边缘表逐像素渐变，任意形状边缘强度一致。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter

from ...behavior.body.path import build_body_path
from ...states import FALL, FLY
from ..gradient import shape_gradient

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class GlowLayer:
    """身体外辉光（形状感知渐变 + clip body path）。"""

    name = "glow"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return True

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        cfg = ctx.cfg
        bump = min(max(ctx.deform, 0) / max(ctx.max_bump, 0.01), 1.0)
        dent = min(max(-ctx.deform, 0) / max(ctx.max_dent, 0.01), 1.0)
        boost = int(bump * cfg.glow_bump_boost - dent * cfg.glow_dent_boost)
        if ctx.state == FLY:
            boost += cfg.glow_fly_boost
        elif ctx.state == FALL:
            boost += int(ctx.squash * cfg.glow_fall_boost_mul)
        path = build_body_path(ctx)
        qimg, x0, y0, w, h = shape_gradient(ctx, path, cfg.glow_stops, boost)  # type: ignore[arg-type]  # 动态类型（Qt/numpy 多态）
        if qimg is None:
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.save()
        p.setClipPath(path)
        p.drawImage(x0, y0, qimg)
        p.restore()
