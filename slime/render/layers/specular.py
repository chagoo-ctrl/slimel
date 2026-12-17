"""Liquid Glass 镜面高光层（R4，自 SlimeRenderer.draw_specular 原样搬迁）。

顶部环境光高光斑：白色径向渐变椭圆，clip 在身体轮廓内。位置在身体上半部；
水滴状态落在质心上方（肩部），粘墙时被轮廓裁切。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QPainter, QRadialGradient

from ...behavior.body.path import build_body_path

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class SpecularLayer:
    """顶部白色径向渐变镜面高光。"""

    name = "specular"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return True

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        cfg = ctx.cfg
        path = build_body_path(ctx)
        p.save()
        p.setClipPath(path)
        sx = ctx.body_cx
        sy = ctx.body_cy - ctx.R * cfg.specular_y_offset
        rx = ctx.R * cfg.specular_rx_mul
        ry = ctx.R * cfg.specular_ry_mul
        grad = QRadialGradient(sx, sy, rx)
        a = cfg.specular_alpha
        grad.setColorAt(0.0, QColor(255, 255, 255, a))
        grad.setColorAt(cfg.specular_mid_stop,
                        QColor(255, 255, 255, int(a * cfg.specular_mid_alpha_ratio)))
        grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(QPointF(sx, sy), rx, ry)
        p.restore()
