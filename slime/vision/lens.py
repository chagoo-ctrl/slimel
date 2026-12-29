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
from typing import TYPE_CHECKING, Any, Iterable, Optional, Tuple

import numpy as np
from PySide6.QtGui import QImage

from ..behavior.body.path import build_body_path
from ..states import MENU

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
    cached = getattr(ctx, "_edge_table_cache", None)
    if cached is not None:
        return cached
    return _build_edge_table(ctx, n)


def begin_edge_table_cache(ctx: "SlimeBall") -> Tuple["np.ndarray", "np.ndarray"]:
    """物理更新完成后调用：缓存本帧边缘表。

    跨帧缓存（PERF-1）：若形状签名与上一帧一致，直接复用上一帧边缘表，
    跳过 720 次 ``pointAtPercent``（原热点 ~4.5ms/帧）；签名变化（任何形变、
    触手、菜单开合等）时重建。``end_edge_table_cache`` 只释放帧内缓存，
    跨帧缓存保留到签名变化为止。
    """
    sig = _edge_signature(ctx)
    xframe = getattr(ctx, "_xframe_edge", None)
    if sig is not None and xframe is not None and xframe[0] == sig:
        ctx._edge_table_cache = (xframe[1], xframe[2])
        return ctx._edge_table_cache
    table = _build_edge_table(ctx)
    if sig is not None:
        ctx._xframe_edge = (sig, table[0], table[1])
    ctx._edge_table_cache = table
    return table


def _tentacles_key(tentacles: "Optional[Iterable[Any]]") -> tuple:
    """触手列表 → 可哈希元组（形状签名用）。"""
    if not tentacles:
        return ()
    out = []
    for tc in tentacles:
        out.append(
            (
                float(tc.get("base_angle", 0.0)),
                float(tc.get("tip_dist", 0.0)),
                float(tc.get("tip_hw", 0.0)),
                float(tc.get("growth", 0.0)),
                float(tc.get("base_r", 0.0)),
                float(tc.get("base_hw", 0.0)),
            )
        )
    return tuple(out)


def _extra_shapes_key(shapes: "Optional[Iterable[Any]]") -> tuple:
    """extra_shapes 列表 → 可哈希元组（形状签名用）。"""
    if not shapes:
        return ()
    out = []
    for s in shapes:
        out.append(
            (
                str(s.get("type", "")),
                float(s.get("cx", 0.0)),
                float(s.get("cy", 0.0)),
                float(s.get("r", 0.0)),
                float(s.get("hw", 0.0)),
                float(s.get("hh", 0.0)),
                float(s.get("angle", 0.0)),
            )
        )
    return tuple(out)


def _waves_key(waves: "Optional[Iterable[Any]]") -> tuple:
    """wander_waves 相位列表 → 可哈希元组（形状签名用）。"""
    if not waves:
        return ()
    return tuple(float(w) for w in waves)


def _edge_signature(ctx: "SlimeBall"):
    """跨帧边缘表缓存签名。

    返回 ``None`` 表示本帧不可跨帧缓存（MENU 形状随面板开合连续变化，收益低），
    否则返回一个可哈希元组，覆盖 ``build_body_path`` 读取的全部运行时形状输入。
    形状是这些输入（连同不可编辑的 cfg 常量）的纯函数，签名相等 ⇔ 轮廓相等，
    因此签名不变时可直接复用上一帧边缘表，省掉 720 次 ``pointAtPercent``。
    """
    state = getattr(ctx, "state", "")
    if state == MENU:
        return None
    body_cx = float(getattr(ctx, "body_cx", 0.0))
    body_cy = float(getattr(ctx, "body_cy", 0.0))
    n = 0
    cfg = getattr(ctx, "cfg", None)
    if cfg is not None:
        n = int(getattr(cfg, "edge_table_samples", 0) or 0)
    return (
        state,
        float(getattr(ctx, "R", 0.0)),
        float(getattr(ctx, "S", 1.0)),
        float(getattr(ctx, "cx", body_cx)) - body_cx,
        float(getattr(ctx, "cy", body_cy)) - body_cy,
        float(getattr(ctx, "ax", body_cx)) - body_cx,
        float(getattr(ctx, "ay", body_cy)) - body_cy,
        float(getattr(ctx, "wake_amt", 0.0)),
        float(getattr(ctx, "wake_angle", 0.0)),
        float(getattr(ctx, "stretch_amt", 0.0)),
        float(getattr(ctx, "stretch_dir", 0.0)),
        float(getattr(ctx, "squash", 0.0)),
        float(getattr(ctx, "stick_nx", 0.0)),
        float(getattr(ctx, "stick_ny", 0.0)),
        float(getattr(ctx, "deform", 0.0)),
        float(getattr(ctx, "deform_angle", 0.0)),
        int(getattr(ctx, "poly_sides", 0) or 0),
        float(getattr(ctx, "poly_morph", 0.0) or 0.0),
        float(getattr(ctx, "wander_shape", 0.0) or 0.0),
        float(getattr(ctx, "wander_dir_x", 0.0) or 0.0),
        float(getattr(ctx, "wander_dir_y", 0.0) or 0.0),
        _tentacles_key(getattr(ctx, "tentacles", None)),
        _extra_shapes_key(getattr(ctx, "extra_shapes", None)),
        _waves_key(getattr(ctx, "wander_waves", None)),
        float(getattr(ctx, "busy_wave_strength", 0.0) or 0.0),
        float(getattr(ctx, "busy_wave_phase", 0.0) or 0.0),
        n,
    )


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


def _bilinear_into(
    src: "np.ndarray", sx: "np.ndarray", sy: "np.ndarray", valid: "np.ndarray", h: int, w: int, dst: "np.ndarray"
) -> None:
    """对 src 数组在 (sx,sy) 处双线性采样，写入 dst；valid 外保持 dst 原值（应已清零）。"""
    x0 = np.floor(sx).astype(np.intp)
    y0 = np.floor(sy).astype(np.intp)
    x1 = x0 + 1
    y1 = y0 + 1
    fx = (sx - x0)[..., None]
    fy = (sy - y0)[..., None]
    v = valid & (x0 >= 0) & (y0 >= 0) & (x1 < w) & (y1 < h)
    if not np.any(v):
        return
    idx_tl = (np.clip(y0, 0, h - 1), np.clip(x0, 0, w - 1))
    idx_tr = (np.clip(y0, 0, h - 1), np.clip(x1, 0, w - 1))
    idx_bl = (np.clip(y1, 0, h - 1), np.clip(x0, 0, w - 1))
    idx_br = (np.clip(y1, 0, h - 1), np.clip(x1, 0, w - 1))
    top = src[idx_tl].astype(np.float32) * (1.0 - fx) + src[idx_tr].astype(np.float32) * fx
    bot = src[idx_bl].astype(np.float32) * (1.0 - fx) + src[idx_br].astype(np.float32) * fx
    res = top * (1.0 - fy) + bot * fy
    dst[v] = np.clip(res[v], 0, 255).astype(np.uint8)


def distort(bg_pix: "QPixmap", bg_ox: float, bg_oy: float, ctx: "SlimeBall", cfg: "SlimeConfig") -> QImage:
    """对背景 QPixmap 做透镜扭曲，返回同尺寸 QImage（球外透明）。
    参数
    ----
    bg_pix : QPixmap  原始未扭曲背景（已缩放到内部坐标）
    bg_ox, bg_oy :    背景图左上角在内部画布中的坐标
    ctx :             SlimeBall（提供 body_cx/body_cy 及形状状态）
    cfg :             SlimeConfig（refract_lens_strength）
    """
    img = bg_pix.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    if w == 0 or h == 0:
        return img
    # 只读采样源：直接复用 QImage 缓冲，不做每帧整图 .copy()
    src = np.frombuffer(img.bits(), np.uint8).reshape(h, w, 4)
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
    # 直接写进新 QImage 的缓冲（QImage 自持数据），免结尾 .copy() 二次整图拷贝
    out = QImage(w, h, QImage.Format.Format_ARGB32)
    out.fill(0)
    dst = np.frombuffer(out.bits(), np.uint8).reshape(h, w, 4)
    _bilinear_into(src, sx, sy, inside, h, w, dst)
    return out
