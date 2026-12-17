"""形状感知渐变共享件（R2，自 renderer._shape_gradient 原样迁入）。

沿 body path 建角度→边缘距离查找表，逐像素按 d=dist/edge_d 映射 stops，
glow 与 body 两层共用；距离场按帧缓存到 ctx._grad_dist_cache，两次调用只算一次。
本模块是 render 内的**共享工具**（不是 BODY_LAYERS 中的一层），可被各层复用。
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, List, Tuple

import numpy as np
from PySide6.QtGui import QColor, QImage

from ..vision.lens import _edge_table

if TYPE_CHECKING:
    from slime_ball import SlimeBall
    from PySide6.QtGui import QPainterPath


def shape_gradient(ctx: "SlimeBall", path: "QPainterPath",
                   stops: List[Tuple[float, int, int, int, int]],
                   boost: float = 0.0
                   ) -> Tuple["QImage | None", int, int, int, int]:
    """沿 body path 逐像素做径向形状渐变，返回 (QImage,x0,y0,w,h)。

    退化（包围盒过小）时首元素为 None。stops 为 (pos,r,g,b,a) 元组序列，
    alpha 可加 boost（中心增强）。QImage 返回前 .copy() 脱离 numpy 缓冲区，
    不依赖调用方保活引用（DEV §10.4）。方法体自 SlimeRenderer._shape_gradient
    原样搬迁，仅去掉 self（本函数不读 cfg）。
    """
    cx, cy = ctx.body_cx, ctx.body_cy
    br = path.boundingRect()
    x0 = int(br.left()) - 1
    y0 = int(br.top()) - 1
    w = int(br.width()) + 3
    h = int(br.height()) + 3
    if w < 2 or h < 2:
        return None, 0, 0, 0, 0
    # 帧缓存距离场：key = (x0, y0, w, h, cx, cy)，帧内不变
    cache_key = (x0, y0, w, h, cx, cy)
    dc = getattr(ctx, '_grad_dist_cache', None)
    if dc is not None and dc[0] == cache_key:
        d = dc[1]
    else:
        angs, rads = _edge_table(ctx)
        ys, xs = np.mgrid[0:h, 0:w]
        dx = (xs + x0 - cx).astype(np.float64)
        dy = (ys + y0 - cy).astype(np.float64)
        dists = np.hypot(dx, dy)
        ang = np.arctan2(dy, dx)
        edge_d = np.interp(ang, angs, rads, period=2.0 * math.pi)
        d = np.clip(np.where(edge_d > 0.01, dists / edge_d, 1.0), 0.0, 1.0)
        ctx._grad_dist_cache = (cache_key, d)
    img = np.zeros((h, w, 4), dtype=np.uint8)
    for i in range(len(stops) - 1):
        p0, r0, g0, b0, a0 = stops[i]
        p1, r1, g1, b1, a1 = stops[i + 1]
        mask = (d >= p0) & (d <= p1)
        if not mask.any():
            continue
        t = (d[mask] - p0) / max(p1 - p0, 1e-6)
        img[mask, 0] = (r0 + (r1 - r0) * t).astype(np.uint8)
        img[mask, 1] = (g0 + (g1 - g0) * t).astype(np.uint8)
        img[mask, 2] = (b0 + (b1 - b0) * t).astype(np.uint8)
        img[mask, 3] = np.clip(a0 + (a1 - a0) * t + boost * (1.0 - d[mask]),
                               0, 255).astype(np.uint8)
    img[d > 1.0] = [0, 0, 0, 0]
    qimg = QImage(img.data, w, h, w * 4, QImage.Format_RGBA8888)
    # copy 脱离 numpy 缓冲区，QImage 自持数据，生命周期安全
    return qimg.copy(), x0, y0, w, h
