"""面部层（R6，自 SlimeRenderer.draw_eyes 及三个 _draw_eye_* 原样迁入）。

按 ctx.expression 分发眼睛形状：normal 实心椭圆 / squeeze 对角眯眼 / hollow
空心圆环。位置（_eye_lx/ly、_eye_rx/ry）已由 finalize_eyes 算好并钳制在
body path 内，本层只决定形状。

扩展挂点（本计划不实现表情动效）：未来眉/眼/嘴都在本层按 ctx.expression
分发，只新增私有绘制函数与分支，不碰 compositor/pipeline 的顺序。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

if TYPE_CHECKING:
    from slime_ball import SlimeBall

# 眼睛表情常量（ctx.expression 取值）
EXPR_NORMAL = 'normal'    # 实心椭圆（默认）
EXPR_SQUEEZE = 'squeeze'  # 对角眯眼（∕ ╲，倾斜20°）
EXPR_HOLLOW = 'hollow'    # 空心椭圆（圆环）
# 眯眼表情对角倾斜角（度）
EYE_SQUEEZE_TILT_DEG = 20.0


class FaceLayer:
    """眼睛（三形态）；未来眉眼嘴表情动效的唯一挂点。"""

    name = "face"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return True

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        """按 ctx.expression 分发眼睛形状（normal/hollow 轴对齐不旋转，见 DEV §9.4）。"""
        cfg = ctx.cfg
        eye_r = cfg.eye_r_screen / ctx.S
        eye_r_y = eye_r + cfg.eye_r_y_extra_screen / ctx.S
        color = QColor(cfg.eye_color)
        expr = getattr(ctx, 'expression', None) or EXPR_NORMAL
        if expr == EXPR_SQUEEZE:
            self._draw_eye_squeeze(p, ctx, eye_r, eye_r_y, color)
        elif expr == EXPR_HOLLOW:
            self._draw_eye_hollow(p, ctx, eye_r, eye_r_y, color)
        else:
            self._draw_eye_normal(p, ctx, eye_r, eye_r_y, color)

    @staticmethod
    def _draw_eye_normal(p: QPainter, ctx: "SlimeBall", eye_r: float,
                         eye_r_y: float, color: QColor) -> None:
        """默认实心椭圆。"""
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(ctx._eye_lx, ctx._eye_ly), eye_r, eye_r_y)
        p.drawEllipse(QPointF(ctx._eye_rx, ctx._eye_ry), eye_r, eye_r_y)

    @staticmethod
    def _draw_eye_squeeze(p: QPainter, ctx: "SlimeBall", eye_r: float,
                          eye_r_y: float, color: QColor) -> None:
        """对角眯眼：每只眼两条线段在鼻侧汇合成尖的 V 形，整体倾斜 20°。

        左眼顺时针 +20°、右眼逆时针 -20°（镜像对称），外眼角上扬呈 ∕ ╲。
        用粗笔画折线（RoundCap/RoundJoin）得到圆润角形。"""
        pen = QPen(color)
        pen.setWidthF(eye_r * ctx.cfg.eye_squeeze_stroke_ratio)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        tilt = EYE_SQUEEZE_TILT_DEG  # 对角倾斜角（度）
        # 左眼 < ：尖在右（鼻侧），上下端向左张开；顺时针转 20°
        lx, ly = ctx._eye_lx, ctx._eye_ly
        p.save()
        p.translate(lx, ly)
        p.rotate(tilt)
        path_l = QPainterPath()
        path_l.moveTo(-eye_r, -eye_r_y)
        path_l.lineTo(eye_r, 0.0)
        path_l.lineTo(-eye_r, eye_r_y)
        p.drawPath(path_l)
        p.restore()
        # 右眼 > ：尖在左（鼻侧），上下端向右张开；逆时针转 20°（镜像）
        rx, ry = ctx._eye_rx, ctx._eye_ry
        p.save()
        p.translate(rx, ry)
        p.rotate(-tilt)
        path_r = QPainterPath()
        path_r.moveTo(eye_r, -eye_r_y)
        path_r.lineTo(-eye_r, 0.0)
        path_r.lineTo(eye_r, eye_r_y)
        p.drawPath(path_r)
        p.restore()

    @staticmethod
    def _draw_eye_hollow(p: QPainter, ctx: "SlimeBall", eye_r: float,
                         eye_r_y: float, color: QColor) -> None:
        """空心椭圆：外椭圆挖去内椭圆（内轴=外轴×eye_hollow_ratio），
        OddEvenFill 成圆环，内孔透明露出身体/折射。"""
        ratio = ctx.cfg.eye_hollow_ratio
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for ex, ey in ((ctx._eye_lx, ctx._eye_ly),
                       (ctx._eye_rx, ctx._eye_ry)):
            path = QPainterPath()
            path.addEllipse(QPointF(ex, ey), eye_r, eye_r_y)
            path.addEllipse(QPointF(ex, ey), eye_r * ratio, eye_r_y * ratio)
            p.drawPath(path)
