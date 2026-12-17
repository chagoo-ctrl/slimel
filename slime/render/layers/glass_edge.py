"""Liquid Glass 边缘光层（R4，自 SlimeRenderer.draw_glass_edge 原样搬迁）。

沿实时身体轮廓画两层描边：外层宽淡冷光晕 + 内层窄亮白高光。描的是
build_body_path 的 path，水滴/压扁/拉长/膜变形时自动适配。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter

from ...behavior.body.path import build_body_path
from ...gfx.pen import rounded_pen

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class GlassEdgeLayer:
    """外层宽淡 + 内层窄亮的双层玻璃边缘描边。"""

    name = "glass_edge"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return True

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        cfg = ctx.cfg
        path = build_body_path(ctx)
        p.setBrush(Qt.NoBrush)
        # 外层：宽而淡，模拟玻璃厚度与边缘折射光晕
        pen_out = rounded_pen(cfg.glass_edge_color, cfg.glass_edge_width_out,
                              cfg.glass_edge_alpha_out)
        p.setPen(pen_out)
        p.drawPath(path)
        # 内层：窄而亮，边缘镜面高光
        pen_in = rounded_pen(cfg.glass_edge_color_in, cfg.glass_edge_width_in,
                             cfg.glass_edge_alpha_in)
        p.setPen(pen_in)
        p.drawPath(path)
