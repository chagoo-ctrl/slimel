"""球面透镜扭曲：把球后背景按身体轮廓做径向折射重映射。
原理
----
对球内每个像素，从透镜中心（body_cx, body_cy）出发作射线：
1. 沿射线求与 body path 的交点距离 edge_d（按角度查预计算表）；
2. 归一化 t = d / edge_d（0=中心，1=边缘）；
3. 用透镜函数 src_t = t*(1 - k*(1-t²)) 重映射——中心放大、边缘压缩，
   模拟凸透镜折射；
4. 从原始背景图双线性采样 src 坐标。
因为 edge_d 是逐角度按实时轮廓算的，圆形/飞行椭球/粘墙压扁/膜凸起/水滴
锥尖全部自动适配：水滴尖端方向 edge_d 大，放大沿锥轴延伸（锥形棱镜感）；
飞行时沿拉伸方向 edge_d 大（椭球透镜）；凸起方向 edge_d 局部变大（局部
放大镜）。
性能：只处理背景包围盒区域（约 90×90 内部像素），numpy 向量化，每帧 <1ms。
边缘表（_edge_table）支持帧缓存，避免一帧内 lens.distort 与 renderer
重复采样 720 点。
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Optional, Tuple
import numpy as np
from PySide6.QtGui import QImage
from ..behavior.body.path import build_body_path

if TYPE_CHECKING:
    import numpy as np
    from PySide6.QtGui import QPixmap
    from slime_ball import SlimeBall
    from ..config import SlimeConfig


def _edge_table(ctx: "SlimeBall", n: int = 0) -> Tuple["np.ndarray", "np.ndarray"]:
    """沿 body path 采样 n 个点，返回按角度排序的 (angles, radii)。
    要求 body path 对透镜中心星形凸（本项目所有状态均满足）。

    帧缓存：若 ctx._edge_table_cache 已由 begin_edge_table_cache 设置，
    则直接复用，避免一帧内 lens.distort 与 renderer._shape_gradient/
    draw_cursor_mirror 重复采样 720 点。
    """
    cached = getattr(ctx, '_edge_table_cache', None)
    if cached is not None:
        return cached
    return _build_edge_table(ctx, n)


def begin_edge_table_cache(ctx: "SlimeBall") -> Tuple["np.ndarray", "np.ndarray"]:
    """物理更新完成后调用：缓存本帧边缘表（依赖 body path，帧内不变）。"""
    ctx._edge_table_cache = _build_edge_table(ctx)
    return ctx._edge_table_cache


def end_edge_table_cache(ctx: "SlimeBall") -> None:
    """渲染结束后释放本帧边缘表缓存。"""
    ctx._edge_table_cache = None


def _build_edge_table(ctx: "SlimeBall", n: int = 0) -> Tuple["np.ndarray", "np.ndarray"]:
    if n <= 0:
        n = ctx.cfg.edge_table_samples
    path = build_body_path(ctx)
    bx = float(ctx.body_cx)
    by = float(ctx.body_cy)
    angs = np.empty(n, dtype=np.float64)
    rads = np.empty(n, dtype=np.float64)
    for i in range(n):
        pt = path.pointAtPercent(i / n)
        dx = pt.x() - bx
        dy = pt.y() - by
        angs[i] = math.atan2(dy, dx)
        rads[i] = math.hypot(dx, dy)
    # 按角度排序（path 采样顺序不保证角度单调）
    order = np.argsort(angs)
    return angs[order], rads[order]


def _bilinear(src: "np.ndarray", sx: "np.ndarray", sy: "np.ndarray",
              valid: "np.ndarray", h: int, w: int) -> "np.ndarray":
    """对 src 数组在 (sx,sy) 处双线性采样，valid 外返回 0。"""
    x0 = np.floor(sx).astype(np.intp)
    y0 = np.floor(sy).astype(np.intp)
    x1 = x0 + 1
    y1 = y0 + 1
    fx = (sx - x0)[..., None]
    fy = (sy - y0)[..., None]
    v = valid & (x0 >= 0) & (y0 >= 0) & (x1 < w) & (y1 < h)
    dst = np.zeros_like(src)
    if not np.any(v):
        return dst
    idx_tl = (np.clip(y0, 0, h - 1), np.clip(x0, 0, w - 1))
    idx_tr = (np.clip(y0, 0, h - 1), np.clip(x1, 0, w - 1))
    idx_bl = (np.clip(y1, 0, h - 1), np.clip(x0, 0, w - 1))
    idx_br = (np.clip(y1, 0, h - 1), np.clip(x1, 0, w - 1))
    top = src[idx_tl].astype(np.float32) * (1.0 - fx) + \
          src[idx_tr].astype(np.float32) * fx
    bot = src[idx_bl].astype(np.float32) * (1.0 - fx) + \
          src[idx_br].astype(np.float32) * fx
    res = top * (1.0 - fy) + bot * fy
    dst[v] = np.clip(res[v], 0, 255).astype(np.uint8)
    return dst


def distort(bg_pix: "QPixmap", bg_ox: float, bg_oy: float,
            ctx: "SlimeBall", cfg: "SlimeConfig") -> QImage:
    """对背景 QPixmap 做透镜扭曲，返回同尺寸 QImage（球外透明）。
    参数
    ----
    bg_pix : QPixmap  原始未扭曲背景（已缩放到内部坐标）
    bg_ox, bg_oy :    背景图左上角在内部画布中的坐标
    ctx :             SlimeBall（提供 body_cx/body_cy 及形状状态）
    cfg :             SlimeConfig（refract_lens_strength）
    """
    img = bg_pix.toImage().convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    if w == 0 or h == 0:
        return img
    ptr = img.bits()
    src = np.frombuffer(ptr, np.uint8).reshape(h, w, 4).copy()
    # 透镜中心在背景图中的像素坐标
    bx = ctx.body_cx - bg_ox
    by = ctx.body_cy - bg_oy
    angs, rads = _edge_table(ctx)
    ys, xs = np.mgrid[0:h, 0:w]
    dx = xs.astype(np.float64) - bx
    dy = ys.astype(np.float64) - by
    d = np.hypot(dx, dy)
    ang = np.arctan2(dy, dx)
    # 逐角度查边缘距离（周期 2π）
    edge_d = np.interp(ang, angs, rads, period=2.0 * math.pi)
    t = d / np.maximum(edge_d, 0.001)
    inside = t <= 1.0
    # 凸透镜函数：中心放大、边缘压缩
    k = cfg.refract_lens_strength
    src_t = t * (1.0 - k * (1.0 - t * t))
    src_d = edge_d * src_t
    safe_d = np.where(d > 1e-4, d, 1.0)
    ux = dx / safe_d
    uy = dy / safe_d
    sx = bx + ux * src_d
    sy = by + uy * src_d
    dst = _bilinear(src, sx, sy, inside, h, w)
    # numpy 数组 -> QImage
    out = QImage(dst.data, w, h, w * 4, QImage.Format_ARGB32)
    return out.copy()  # copy 脱离 numpy 缓冲区
