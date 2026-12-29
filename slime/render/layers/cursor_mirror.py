"""光标镜像倒影层（R5，自 SlimeRenderer.draw_cursor_mirror 原样搬迁）。

把真实系统光标图案关于球面切线做镜像渲染，像水面/哈哈镜倒影：
- 从鼠标位置到球心连线，在球面交点 M 处做切线镜像；
- 透明度随鼠标到切线的距离衰减；
- 根据 M 点边缘曲率做非均匀缩放（哈哈镜：曲率大处缩小更多）。
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Optional, Tuple

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter

from ...behavior.body.path import build_body_path
from ...vision.lens import _edge_table
from ..edge_curvature import estimate_edge_curvature

if TYPE_CHECKING:
    from slime_ball import SlimeBall


def _scaled_cursor(
    pm: Any, iw: float, ih: float, blur: float, cache: Optional[Tuple[Any, Any, Any]]
) -> Tuple[Any, Any]:
    """按 (源 pm 身份, 目标尺寸, blur) 缓存光标图案缩放结果（PERF-3）。

    cache 形如 ``(pm, (iw_key, ih_key, blur), draw_pm)`` 或 ``None``；命中时返回
    ``(缓存的 draw_pm, 原 cache)``，未命中时重算并返回 ``(新 draw_pm, 新 cache)``。
    ``pm`` 用身份比较（``is``）而非值比较，避免 QPixmap 逐像素比较；``iw/ih``
    用 ``int`` 取整与 ``scaled`` 的截断行为一致，保证 key 只在结果真变化时失效。
    """
    key = (int(iw), int(ih), blur)
    if cache is not None and cache[0] is pm and cache[1] == key:
        return cache[2], cache
    if 0.0 < blur < 1.0:
        small = pm.scaled(
            max(1, int(iw * blur)),
            max(1, int(ih * blur)),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        draw_pm = small.scaled(
            int(iw), int(ih), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    else:
        draw_pm = pm.scaled(
            int(iw), int(ih), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    return draw_pm, (pm, key, draw_pm)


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
        nx, ny = dx / dist, dy / dist  # 法线（径向向外）
        tx, ty = -ny, nx  # 切线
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
        draw_pm, ctx._cursor_mirror_cache = _scaled_cursor(pm, iw, ih, blur, ctx._cursor_mirror_cache)
        hs_x = ctx._cursor_hs[0] / ctx.S
        hs_y = ctx._cursor_hs[1] / ctx.S
        p.save()
        p.setClipPath(path)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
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
