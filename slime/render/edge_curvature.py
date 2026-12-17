"""边缘曲率估计共享件（自 renderer._estimate_edge_curvature 原样迁入）。

光标倒影层（cursor_mirror）按身体边缘曲率做凸面镜非均匀缩放，需要 1/曲率半径。
三点外接圆公式，无 path.contains 调用，O(1) 边缘表查找。
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .config import SlimeConfig  # noqa: F401  # 仅类型注解
    from slime_ball import SlimeBall


def estimate_edge_curvature(cx: float, cy: float, ang: float, edge_d: float,
                            angs: "np.ndarray", rads: "np.ndarray",
                            cfg: "SlimeConfig") -> float:
    """估计 body path 在 ang 方向边缘处的曲率（1/曲率半径）。

    用边缘表查 ang±delta 处半径，三点外接圆公式计算曲率；三点共线（area≈0）
    返回 0（直线边缘曲率为 0）。方法体原样搬迁，逻辑不变。
    """
    delta = cfg.curvature_delta
    d1 = float(np.interp(ang - delta, angs, rads, period=2.0 * math.pi))
    d2 = float(np.interp(ang + delta, angs, rads, period=2.0 * math.pi))
    p0x, p0y = cx + math.cos(ang) * edge_d, cy + math.sin(ang) * edge_d
    p1x = cx + math.cos(ang - delta) * d1
    p1y = cy + math.sin(ang - delta) * d1
    p2x = cx + math.cos(ang + delta) * d2
    p2y = cy + math.sin(ang + delta) * d2
    a = math.hypot(p2x - p1x, p2y - p1y)
    b = math.hypot(p2x - p0x, p2y - p0y)
    c = math.hypot(p0x - p1x, p0y - p1y)
    area = abs(
        p1x * (p0y - p2y) + p0x * (p2y - p1y) + p2x * (p1y - p0y)) * 0.5
    if area < 1e-4:
        return 0.0
    r_curve = a * b * c / (4.0 * area)
    return 1.0 / max(r_curve, cfg.curvature_min_radius)
