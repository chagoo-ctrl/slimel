"""纯几何工具：切线、圆角、多边形、水滴几何、射线求交。
所有函数无副作用，不依赖 ctx，可独立单测。
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple


def _outer_tangent(
    B: Tuple[float, float], R: float, P: Tuple[float, float], Q: Tuple[float, float]
) -> Optional[Tuple[float, float]]:
    """从点 P 对圆 (B,R) 作两条切线，返回离 Q 较远的外切点 (x,y)。
    P 在圆内时返回 None。切线角 alpha=acos(R/d)（不是 asin）。"""
    dx, dy = P[0] - B[0], P[1] - B[1]
    d = math.hypot(dx, dy)
    if d <= R:
        return None
    alpha = math.acos(min(1.0, R / d))
    ux, uy = dx / d, dy / d
    vx, vy = -uy, ux
    ca, sa = math.cos(alpha), math.sin(alpha)
    T1 = (B[0] + R * (ca * ux - sa * vx), B[1] + R * (ca * uy - sa * vy))
    T2 = (B[0] + R * (ca * ux + sa * vx), B[1] + R * (ca * uy + sa * vy))
    d1 = math.hypot(T1[0] - Q[0], T1[1] - Q[1])
    d2 = math.hypot(T2[0] - Q[0], T2[1] - Q[1])
    return T1 if d1 > d2 else T2


def _corner_blend_points(
    V: Tuple[float, float], e_prev: Tuple[float, float], e_next: Tuple[float, float], s: float, n: float, seg: int
) -> List[Tuple[float, float]]:
    """斜坐标超椭圆圆角（DEV.md §17.4.1）。
    顶点 V，e_prev/e_next 为从 V 分别指向前后相邻顶点的单位向量（夹角任意）。
    圆角曲线方程 (s-u)^n+(s-v)^n=s^n（P=V+u*e_prev+v*e_next），中心在
    V+s*e_prev+s*e_next；n=2 为标准圆弧，n=4 更方，n=1 直切角。
    返回从 V+s*e_prev（入边端点）到 V+s*e_next（出边端点）的点列表（含两端），
    沿多边形环绕方向排列，可直接拼进轮廓点列。
    """
    if s <= 1e-6 or seg < 1:
        return [(V[0], V[1]), (V[0], V[1])]
    pts = []
    for k in range(seg + 1):
        t = 1.0 - k / seg  # 1 → 0：e_prev 端 → e_next 端
        u = s * t
        v = s * (1.0 - (1.0 - (1.0 - t) ** n) ** (1.0 / n))
        pts.append((V[0] + u * e_prev[0] + v * e_next[0], V[1] + u * e_prev[1] + v * e_next[1]))
    return pts


def smooth_polygon(
    vertices: List[Tuple[float, float]], sizes: Sequence[float], n: float, seg: int
) -> List[Tuple[float, float]]:
    """凸多边形超椭圆平滑（DEV.md §17.4.2）。
    vertices: 有序顶点列表（凸，逆时针或顺时针）。
    sizes: 每顶点圆角大小（标量或列表）。
    n: 超椭圆幂次。seg: 每圆角采样数。
    返回点列表（可喂 smooth_path）。
    """
    m = len(vertices)
    if isinstance(sizes, (int, float)):
        sizes = [sizes] * m
    pts = []
    for i in range(m):
        V = vertices[i]
        V_prev = vertices[(i - 1) % m]
        V_next = vertices[(i + 1) % m]
        ep = (V_prev[0] - V[0], V_prev[1] - V[1])
        en = (V_next[0] - V[0], V_next[1] - V[1])
        lp = math.hypot(*ep)
        ln = math.hypot(*en)
        if lp < 1e-9 or ln < 1e-9:
            pts.append(V)
            continue
        e_prev = (ep[0] / lp, ep[1] / lp)
        e_next = (en[0] / ln, en[1] / ln)
        s = min(sizes[i], lp * 0.45, ln * 0.45)
        pts.extend(_corner_blend_points(V, e_prev, e_next, s, n, seg))
    return pts


def _regular_polygon_vertices(
    cx: float, cy: float, sides: int, R_poly: float, rotation: float = 0.0
) -> List[Tuple[float, float]]:
    """正多边形顶点列表（第一个顶点在正上方）。"""
    verts = []
    for i in range(sides):
        a = -math.pi / 2 + rotation + 2 * math.pi * i / sides
        verts.append((cx + R_poly * math.cos(a), cy + R_poly * math.sin(a)))
    return verts


def _polygon_edge_radii(
    cx: float, cy: float, sides: int, R_poly: float, corner_s: float, n: float, seg: int = 10, rotation: float = 0.0
) -> Tuple[List[float], List[float]]:
    """正多边形超椭圆平滑后的角度→半径查找表。
    返回 (angles, radii) 两个列表，按角度排序，供逐角插值。"""
    verts = _regular_polygon_vertices(cx, cy, sides, R_poly, rotation)
    pts = []
    for i in range(sides):
        V = verts[i]
        V_next = verts[(i + 1) % sides]
        ep = (verts[(i - 1) % sides][0] - V[0], verts[(i - 1) % sides][1] - V[1])
        en = (V_next[0] - V[0], V_next[1] - V[1])
        lp = math.hypot(*ep)
        ln = math.hypot(*en)
        e_prev = (ep[0] / lp, ep[1] / lp)
        e_next = (en[0] / ln, en[1] / ln)
        s = min(corner_s, lp * 0.45, ln * 0.45)
        corner_pts = _corner_blend_points(V, e_prev, e_next, s, n, seg)
        pts.extend(corner_pts)
        # 直边中点（保证角度→半径插值覆盖边的中部）
        mid = ((V[0] + V_next[0]) * 0.5, (V[1] + V_next[1]) * 0.5)
        pts.append(mid)
    ar = sorted(((math.atan2(p[1] - cy, p[0] - cx), math.hypot(p[0] - cx, p[1] - cy)) for p in pts), key=lambda x: x[0])
    return [a for a, _ in ar], [r for _, r in ar]


def _interp_angle(angles: Sequence[float], radii: Sequence[float], a: float) -> float:
    """在排序角度表中线性插值半径（处理 -π/π 环绕）。"""
    a = (a + math.pi) % (2 * math.pi) - math.pi  # 归一化到 [-π, π)
    n = len(angles)
    # 跨 -π/π 边界的区间
    if a <= angles[0] or a >= angles[-1]:
        a0, r0 = angles[-1], radii[-1]
        a1, r1 = angles[0] + 2 * math.pi, radii[0]
        aw = a + 2 * math.pi if a <= angles[0] else a
        t = (aw - a0) / max(a1 - a0, 1e-9)
        return r0 + (r1 - r0) * t
    # 二分查找中间区间
    lo, hi = 0, n - 1
    while lo < hi - 1:
        mid = (lo + hi) // 2
        if angles[mid] <= a:
            lo = mid
        else:
            hi = mid
    a0, a1 = angles[lo], angles[hi]
    r0, r1 = radii[lo], radii[hi]
    t = (a - a0) / max(a1 - a0, 1e-9)
    return r0 + (r1 - r0) * t


def _teardrop_geometry(
    bx: float,
    by: float,
    R: float,
    ax: float,
    ay: float,
    tip_hw: float,
    corner_ratio: float,
    corner_n: float,
    arc_seg: int,
    smooth_range: float,
    min_tip_ratio: float,
) -> Optional[Dict]:
    """台型+圆几何计算（DEV.md §17.4.4）。
    给定圆心 B(bx,by)、半径 R、锚点 A(ax,ay)、平顶半宽 tip_hw，
    计算切线点、圆角点等。返回 dict 或 None（退化时）。
    水滴（build_teardrop_path）和触手（prim_tentacle_path）共用此函数的切线/圆角几何。
    """
    dx, dy = ax - bx, ay - by
    tip = math.hypot(dx, dy)
    if tip < R * min_tip_ratio:
        return None
    ux, uy = dx / tip, dy / tip  # B→A 单位向量
    vx, vy = -uy, ux  # 垂直方向
    if tip < R * (1.0 + smooth_range):
        tw = (tip - R) / (smooth_range * R)
        tw = tw * tw * (3.0 - 2.0 * tw)
    else:
        tw = 1.0
    w = tip_hw * tw
    A_left = (ax + w * vx, ay + w * vy)
    A_right = (ax - w * vx, ay - w * vy)
    if w <= 0.01:
        alpha = math.acos(min(1.0, R / tip))
        ca, sa = math.cos(alpha), math.sin(alpha)
        T_right = (bx + R * (ca * ux - sa * vx), by + R * (ca * uy - sa * vy))
        T_left = (bx + R * (ca * ux + sa * vx), by + R * (ca * uy + sa * vy))
        a_right, a_left = -alpha, alpha
        cap_pts = [(ax, ay)]
    else:
        T_left = _outer_tangent((bx, by), R, A_left, A_right)  # type: ignore[assignment]  # 遗留：None/float/int 兼容
        T_right = _outer_tangent((bx, by), R, A_right, A_left)  # type: ignore[assignment]  # 遗留：None/float/int 兼容
        if T_left is None or T_right is None:
            return None

        def _angle(T: Tuple[float, float]) -> float:
            tx, ty = T[0] - bx, T[1] - by
            return math.atan2(tx * vx + ty * vy, tx * ux + ty * uy)

        a_right = _angle(T_right)
        a_left = _angle(T_left)
        s_corner = min(w * corner_ratio, w * 0.95)
        seg_c = max(3, int(arc_seg * s_corner / max(R, 1)))
        cap_pts = []
        # 左角：入边 T_left→A_left，出边 -v（指向 A_right）
        e_in_l = (T_left[0] - A_left[0], T_left[1] - A_left[1])
        el = math.hypot(*e_in_l)
        e_prev_l = (e_in_l[0] / el, e_in_l[1] / el)
        e_next_l = (-vx, -vy)
        cl = min(s_corner, el * 0.9)
        cap_pts.extend(_corner_blend_points(A_left, e_prev_l, e_next_l, cl, corner_n, seg_c))
        # 右角：入边 +v（来自 A_left），出边 A_right→T_right
        e_prev_r = (vx, vy)
        e_out_r = (T_right[0] - A_right[0], T_right[1] - A_right[1])
        er = math.hypot(*e_out_r)
        e_next_r = (e_out_r[0] / er, e_out_r[1] / er)
        cr = min(s_corner, er * 0.9)
        cap_pts.extend(_corner_blend_points(A_right, e_prev_r, e_next_r, cr, corner_n, seg_c))
    return {
        "bx": bx,
        "by": by,
        "R": R,
        "ux": ux,
        "uy": uy,
        "vx": vx,
        "vy": vy,
        "T_left": T_left,
        "T_right": T_right,
        "a_left": a_left,
        "a_right": a_right,
        "cap_pts": cap_pts,
        "arc_seg": arc_seg,
    }


def _rounded_rect_edge(
    cx: float, cy: float, hw: float, hh: float, corner_s: float, n: float, dx: float, dy: float
) -> Tuple[float, float]:
    """射线 (cx,cy)+t*(dx,dy) 与「轴对齐矩形+超椭圆圆角」的交点（DEV.md §17.4.3）。
    直边解析解；圆角区二分求解。"""
    ax, ay = abs(dx), abs(dy)
    s = min(corner_s, hw, hh)
    iw, ih = hw - s, hh - s
    if ay > 1e-12:
        t_top = hh / ay
        if ax * t_top <= iw + 1e-9:
            return cx + dx * t_top, cy + dy * t_top
    if ax > 1e-12:
        t_right = hw / ax
        if ay * t_right <= ih + 1e-9:
            return cx + dx * t_right, cy + dy * t_right
    if s <= 1e-6:
        t = min(hw / max(ax, 1e-12), hh / max(ay, 1e-12))
        return cx + dx * t, cy + dy * t
    t0 = 0.0
    if ax > 1e-12:
        t0 = max(t0, iw / ax)
    if ay > 1e-12:
        t0 = max(t0, ih / ay)

    def f(t: float) -> float:
        return (max(0.0, ay * t - ih)) ** n + (max(0.0, ax * t - iw)) ** n - s**n

    lo, hi = t0, max(hw / max(ax, 1e-12), hh / max(ay, 1e-12))
    for _ in range(32):
        mid = (lo + hi) * 0.5
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
    t = (lo + hi) * 0.5
    return cx + dx * t, cy + dy * t


def _ray_segment_t(
    ox: float, oy: float, dx: float, dy: float, p0: Tuple[float, float], p1: Tuple[float, float]
) -> Optional[float]:
    """射线 O+tD（D 为单位向量）与线段 P0-P1 求交，返回正根 t 或 None。"""
    sx = p1[0] - p0[0]
    sy = p1[1] - p0[1]
    denom = dx * sy - dy * sx
    if abs(denom) < 1e-12:
        return None
    t = ((p0[0] - ox) * sy - (p0[1] - oy) * sx) / denom
    u = ((p0[0] - ox) * dy - (p0[1] - oy) * dx) / denom
    if t > 1e-6 and -1e-6 <= u <= 1.0 + 1e-6:
        return t
    return None


def _wander_cap_edge(cx: float, cy: float, geo: Optional[Dict], dx: float, dy: float) -> Optional[Tuple[float, float]]:
    """射线与漫游台型帽（切线段+超椭圆圆角+平顶线段）求交。
    返回沿射线的交点 (x,y)，射线不经过帽区时返回 None。
    帽轮廓折线 = T_left → cap_pts → T_right（DEV.md §17.4.4）。"""
    outline = [geo["T_left"]] + geo["cap_pts"] + [geo["T_right"]]  # type: ignore[index]  # None 兜底索引
    best_t = None
    for i in range(len(outline) - 1):
        t = _ray_segment_t(cx, cy, dx, dy, outline[i], outline[i + 1])
        if t is not None and (best_t is None or t < best_t):
            best_t = t
    if best_t is None:
        return None
    return (cx + dx * best_t, cy + dy * best_t)


def _polygon_area(pts: Sequence[Tuple[float, float]]) -> float:
    """鞋带公式计算有向面积（绝对值为多边形面积，符号表示环绕方向）。"""
    n = len(pts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s * 0.5
