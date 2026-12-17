"""光标镜像倒影层（R5，自 SlimeRenderer.draw_cursor_mirror 原样搬迁）。

把真实系统光标图案关于球面切线做镜像渲染，像水面/哈哈镜倒影：
- 从鼠标位置到球心连线，在球面交点 M 处做切线镜像；
- 透明度随鼠标到切线的距离衰减；
- 根据 M 点边缘曲率做非均匀缩放（哈哈镜：曲率大处缩小更多）。
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter

from ...behavior.body.path import build_body_path
from ...vision.lens import _edge_table
from ..edge_curvature import estimate_edge_curvature

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class CursorMirrorLayer:
    """系统光标在球面上的凸面镜倒影。"""

    name = "cursor_mirror"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return ctx._cursor_pm is not None

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        cfg = ctx.cfg
        path = build_body_path(ctx)
        # 鼠标位置（内部坐标）
        mx = (ctx._cursor_pos.x() - ctx.x()) / ctx.S
        my = (ctx._cursor_pos.y() - ctx.y()) / ctx.S
        cx, cy = ctx.body_cx, ctx.body_cy
        dx, dy = mx - cx, my - cy
        dist = math.hypot(dx, dy)
        if dist < 0.5:
            return
        ang = math.atan2(dy, dx)
        nx, ny = dx / dist, dy / dist          # 法线（径向向外）
        tx, ty = -ny, nx                       # 切线
        # 射线求球面交点 M：用边缘表 O(1) 查找替代 20 次二分 path.contains
        angs, rads = _edge_table(ctx)
        edge_d = float(np.interp(ang, angs, rads, period=2.0 * math.pi))
        if edge_d < 1.0:
            return
        m_x = cx + nx * edge_d
        m_y = cy + ny * edge_d
        # 鼠标到切线的法线距离（球外为正）
        v_n = (mx - m_x) * nx + (my - m_y) * ny
        if v_n <= 0:
            return  # 鼠标在球内或球后，不画倒影
        # 距离透明度衰减
        fade = cfg.mirror_max_dist * ctx.R
        alpha_mul = max(0.0, 1.0 - v_n / fade)
        if alpha_mul < 0.05:
            return
        # 凸面镜成像：曲率半径 R_c，像距 v=uR_c/(2u+R_c)，放大率 m=R_c/(2u+R_c)
        curv = estimate_edge_curvature(cx, cy, ang, edge_d, angs, rads, cfg)
        R_c = 1.0 / max(curv, 1e-4)
        u = v_n
        v = u * R_c / (2.0 * u + R_c)
        m = R_c / (2.0 * u + R_c)
        scale = max(cfg.mirror_min_scale, min(cfg.mirror_max_scale, m * cfg.mirror_scale_mul))
        # 镜像点 P' = M - v*N + m*v_t*T（凸面镜：像在面后 v 处，切向也按 m 缩小）
        v_t = (mx - m_x) * tx + (my - m_y) * ty
        px = m_x - v * nx + m * v_t * tx
        py = m_y - v * ny + m * v_t * ty
        # 光标图案缩放到内部坐标 + 柔光模糊（先缩小再双线性放大）
        pm = ctx._cursor_pm
        iw = pm.width() / ctx.S
        ih = pm.height() / ctx.S
        blur = cfg.mirror_blur
        if 0.0 < blur < 1.0:
            small = pm.scaled(
                max(1, int(iw * blur)), max(1, int(ih * blur)),
                Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            draw_pm = small.scaled(
                iw, ih, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        else:
            draw_pm = pm.scaled(
                iw, ih, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        hs_x = ctx._cursor_hs[0] / ctx.S
        hs_y = ctx._cursor_hs[1] / ctx.S
        p.save()
        p.setClipPath(path)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.translate(px, py)
        # 变换链（后调用先作用于顶点）：
        # rotate(t)→scale(scale_t,-scale_n)→rotate(-t) = 关于切线镜像+缩放
        t_deg = math.degrees(ang) + 90.0
        p.rotate(t_deg)
        p.scale(scale, -scale)
        p.rotate(-t_deg)
        p.setOpacity(cfg.mirror_base_alpha * alpha_mul)
        p.drawPixmap(-hs_x, -hs_y, draw_pm)
        p.restore()
