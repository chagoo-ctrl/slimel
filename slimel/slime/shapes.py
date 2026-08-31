"""身体轮廓构造（纯函数，返回 QPainterPath）。
ctx 为 SlimeBall（鸭子类型），需提供：
    cx, cy, R, body_cx, body_cy, ax, ay, state,
    deform, deform_angle, wake_amt, wake_angle,
    stretch_amt, stretch_dir, squash, stick_nx, stick_ny,
    poly_sides, poly_morph（多边形身体）,
    tentacles（触手列表，每项为 dict: base_angle, tip_dist, tip_hw, growth）,
    wander_shape/wander_dir_x/wander_dir_y/wander_waves（漫游动效意图）
以及状态常量比较（HANG/RELEASE/STICK）。
"""
import math
from PySide6.QtGui import QPainterPath
from .physics import angle_diff, smooth_path
from .states import HANG, RELEASE, STICK, FALL, MENU


def build_body_path(ctx):
    """根据当前状态选择水滴或组合轮廓。触手在 build_combined_body_path 中通过布尔并集合并。

    帧缓存：物理更新完成后调用 begin_body_path_cache(ctx) 缓存本帧路径，
    渲染阶段（glow/body/refraction/glass/specular/mirror/lens/eyes 钳制）
    全部复用同一 QPainterPath，避免一帧构造 10+ 次路径。
    鼠标事件中的命中检测在帧间发生，不使用缓存。
    """
    cached = getattr(ctx, '_body_path_cache', None)
    if cached is not None:
        return cached
    return _build_body_path(ctx)


def begin_body_path_cache(ctx):
    """在物理更新完成、渲染开始前调用：构造并缓存本帧 body path。"""
    ctx._body_path_cache = _build_body_path(ctx)
    return ctx._body_path_cache


def end_body_path_cache(ctx):
    """渲染结束后调用：释放本帧缓存路径。"""
    ctx._body_path_cache = None


def _build_body_path(ctx):
    """实际构造身体轮廓（build_body_path 的无缓存实现）。"""
    if ctx.state in (HANG, RELEASE, FALL):
        return build_teardrop_path(ctx)
    return build_combined_body_path(ctx)


def _outer_tangent(B, R, P, Q):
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


def _corner_blend_points(V, e_prev, e_next, s, n, seg):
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
        t = 1.0 - k / seg          # 1 → 0：e_prev 端 → e_next 端
        u = s * t
        v = s * (1.0 - (1.0 - (1.0 - t) ** n) ** (1.0 / n))
        pts.append((V[0] + u * e_prev[0] + v * e_next[0],
                    V[1] + u * e_prev[1] + v * e_next[1]))
    return pts


def smooth_polygon(vertices, sizes, n, seg):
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


def _regular_polygon_vertices(cx, cy, sides, R_poly, rotation=0.0):
    """正多边形顶点列表（第一个顶点在正上方）。"""
    verts = []
    for i in range(sides):
        a = -math.pi / 2 + rotation + 2 * math.pi * i / sides
        verts.append((cx + R_poly * math.cos(a), cy + R_poly * math.sin(a)))
    return verts


def _polygon_edge_radii(cx, cy, sides, R_poly, corner_s, n, seg=10, rotation=0.0):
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
    ar = sorted(
        ((math.atan2(p[1] - cy, p[0] - cx),
          math.hypot(p[0] - cx, p[1] - cy)) for p in pts),
        key=lambda x: x[0])
    return [a for a, _ in ar], [r for _, r in ar]


def _interp_angle(angles, radii, a):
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


def _teardrop_geometry(bx, by, R, ax, ay, tip_hw, corner_ratio, corner_n,
                       arc_seg, smooth_range, min_tip_ratio):
    """台型+圆几何计算（DEV.md §17.4.4）。

    给定圆心 B(bx,by)、半径 R、锚点 A(ax,ay)、平顶半宽 tip_hw，
    计算切线点、圆角点等。返回 dict 或 None（退化时）。
    水滴（build_teardrop_path）和触手（prim_tentacle_path）共用此函数的切线/圆角几何。
    """
    dx, dy = ax - bx, ay - by
    tip = math.hypot(dx, dy)
    if tip < R * min_tip_ratio:
        return None
    ux, uy = dx / tip, dy / tip   # B→A 单位向量
    vx, vy = -uy, ux              # 垂直方向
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
        T_left = _outer_tangent((bx, by), R, A_left, A_right)
        T_right = _outer_tangent((bx, by), R, A_right, A_left)
        if T_left is None or T_right is None:
            return None

        def _angle(T):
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
        'bx': bx, 'by': by, 'R': R, 'ux': ux, 'uy': uy, 'vx': vx, 'vy': vy,
        'T_left': T_left, 'T_right': T_right,
        'a_left': a_left, 'a_right': a_right,
        'cap_pts': cap_pts, 'arc_seg': arc_seg,
    }


def build_teardrop_path(ctx):
    """圆滑水滴/提起形状：质心 B(body_cx,body_cy)、尖端锚点 A(ax,ay)。

    平顶模式（teardrop_tip_width_screen>0）：A 处是一条垂直于悬挂方向的线段，
    两端点分别对圆作外切线，轮廓 = 远侧圆弧 + 切线段 + 超椭圆圆角 + 平顶线段
    + 超椭圆圆角 + 切线段（台型+圆，DEV.md §17.4.4）。
    平顶宽度为 0 时退化为尖顶（单点两切线）。
    尖端收回时用 smoothstep 平滑收窄平顶，避免「半圆+梯形」突现。
    """
    cfg = ctx.cfg
    geo = _teardrop_geometry(
        ctx.body_cx, ctx.body_cy, ctx.R, ctx.ax, ctx.ay,
        cfg.teardrop_tip_width_screen / ctx.S,
        cfg.teardrop_corner_ratio, cfg.teardrop_corner_n,
        cfg.teardrop_arc_segments, cfg.teardrop_smooth_range,
        cfg.teardrop_min_tip_ratio)
    if geo is None:
        return build_combined_body_path(ctx)
    n_arc = geo['arc_seg']
    near = geo['a_left'] - geo['a_right']
    if near < 0:
        near += 2 * math.pi
    span = 2 * math.pi - near
    bx, by, R = geo['bx'], geo['by'], geo['R']
    ux, uy, vx, vy = geo['ux'], geo['uy'], geo['vx'], geo['vy']
    path = QPainterPath()
    path.moveTo(geo['T_right'][0], geo['T_right'][1])
    for i in range(1, n_arc + 1):
        a = geo['a_right'] - span * i / n_arc
        path.lineTo(bx + R * (math.cos(a) * ux + math.sin(a) * vx),
                    by + R * (math.cos(a) * uy + math.sin(a) * vy))
    for px, py in geo['cap_pts']:
        path.lineTo(px, py)
    path.closeSubpath()
    return path


def _rounded_rect_edge(cx, cy, hw, hh, corner_s, n, dx, dy):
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

    def f(t):
        return (max(0.0, ay * t - ih)) ** n + (max(0.0, ax * t - iw)) ** n - s ** n
    lo, hi = t0, max(hw / max(ax, 1e-12), hh / max(ay, 1e-12))
    for _ in range(32):
        mid = (lo + hi) * 0.5
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
    t = (lo + hi) * 0.5
    return cx + dx * t, cy + dy * t


def _ray_segment_t(ox, oy, dx, dy, p0, p1):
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


def _wander_cap_edge(cx, cy, geo, dx, dy):
    """射线与漫游台型帽（切线段+超椭圆圆角+平顶线段）求交。
    返回沿射线的交点 (x,y)，射线不经过帽区时返回 None。
    帽轮廓折线 = T_left → cap_pts → T_right（DEV.md §17.4.4）。"""
    outline = [geo['T_left']] + geo['cap_pts'] + [geo['T_right']]
    best_t = None
    for i in range(len(outline) - 1):
        t = _ray_segment_t(cx, cy, dx, dy, outline[i], outline[i + 1])
        if t is not None and (best_t is None or t < best_t):
            best_t = t
    if best_t is None:
        return None
    return (cx + dx * best_t, cy + dy * best_t)


# ============================================================================
# build_combined_body_path 形变函数（基底混合层和表面波动层使用）
# ----------------------------------------------------------------------------
# 设计原则：每种形变独立为一个纯函数，接收 (x, y, ...) 返回修改后的 (x, y)。
# 主循环按固定顺序调用，叠加顺序即形变优先级。新增形变只需加一个函数并在
# 管线中插入，不影响其他形变的测试和维护。
#
# 管线顺序（不可随意调换，调换需同步 DEV.md §10.2）：
#   1. wake 尾迹          — 径向偏移 r
#   2. 漫游台型变形        — 径向混合 r
#   3. FLY 拉长           — 沿 stretch_dir 缩放 (x,y)
#   4. STICK/FALL 压扁    — 沿法线压缩、垂直拉伸 (x,y)
#   5. MENU 圆角矩形       — 与圆角矩形边缘径向混合 (x,y)
#   6. 多边形身体          — 与多边形半径径向混合 (x,y)
#   7. 膜变形 deform       — 沿 deform_angle 径向偏移 (x,y)
#   8. 漫游边缘行波        — 高斯角分布径向偏移 (x,y)
#   9. 触手插入（循环后）  — 替换近侧弧段，生成单一闭合路径
# ============================================================================


def _deform_wake(a, r, ctx, cfg):
    """形变1：鼠标在球内划过时的水面尾迹。
    沿 wake_angle 方向的 cos^exponent 分布，幅度 wake_amt，仅修改半径 r。"""
    if ctx.wake_amt <= cfg.wake_amt_threshold:
        return r
    wd = angle_diff(a, ctx.wake_angle)
    return r + max(0.0, math.cos(wd)) ** cfg.wake_exponent * ctx.wake_amt


def _deform_wander_shape(a, r, cx, cy, wgeo, wshape):
    """形变2：漫游台型变形。
    射线与台型帽（平顶线段+外切线+超椭圆圆角）求交，在圆半径与帽交点间径向混合。
    wshape=0 时纯圆，wshape=1 时完整台型。"""
    if wgeo is None:
        return r
    ca, sa = math.cos(a), math.sin(a)
    cap_pt = _wander_cap_edge(cx, cy, wgeo, ca, sa)
    if cap_pt is None:
        return r
    cr = math.hypot(cap_pt[0] - cx, cap_pt[1] - cy)
    return r + (cr - r) * wshape


def _deform_stretch(x, y, cx, cy, ctx, cfg):
    """形变3：FLY 状态沿飞行方向拉长。
    沿 stretch_dir 拉伸 stretch_amt，垂直方向压缩 0.6*stretch_amt（体积守恒感）。"""
    if ctx.stretch_amt <= cfg.stretch_threshold:
        return x, y
    dx, dy = x - cx, y - cy
    cs, sn = math.cos(ctx.stretch_dir), math.sin(ctx.stretch_dir)
    rx = dx * cs + dy * sn
    ry = -dx * sn + dy * cs
    rx *= 1.0 + ctx.stretch_amt
    ry *= 1.0 - ctx.stretch_amt * 0.6
    return (cx + rx * cs - ry * sn,
            cy + rx * sn + ry * cs)


def _deform_squash(x, y, cx, cy, ctx, cfg):
    """形变4：STICK/FALL 状态沿法线压扁。
    沿 stick_nx/stick_ny 外法线方向压缩 squash_compress，垂直方向拉伸 squash_expand。
    STICK 为撞墙压扁，FALL 为撞底竖直压扁（stick_nx=0, stick_ny=1）。"""
    if ctx.state not in (STICK, FALL) or ctx.squash <= cfg.squash_threshold:
        return x, y
    dx, dy = x - cx, y - cy
    nxv, nyv = ctx.stick_nx, ctx.stick_ny
    along = dx * nxv + dy * nyv
    px = dx - along * nxv
    py = dy - along * nyv
    along *= 1.0 - ctx.squash * cfg.squash_compress
    px *= 1.0 + ctx.squash * cfg.squash_expand
    py *= 1.0 + ctx.squash * cfg.squash_expand
    return (cx + along * nxv + px,
            cy + along * nyv + py)


def _deform_menu_morph(x, y, a, morph, rr_cx, rr_cy, rr_hw, rr_hh, rr_s, rr_n, cfg):
    """形变5：MENU 状态圆形→圆角矩形形变。
    沿射线与圆角矩形求交（_rounded_rect_edge），在圆顶点与矩形边缘间径向混合。
    morph=0 纯圆，morph=1 完整圆角矩形。"""
    if morph <= cfg.morph_threshold:
        return x, y
    ca, sa = math.cos(a), math.sin(a)
    rx, ry = _rounded_rect_edge(rr_cx, rr_cy, rr_hw, rr_hh, rr_s, rr_n, ca, sa)
    return (x + (rx - x) * morph,
            y + (ry - y) * morph)


def _deform_poly(x, y, a, cx, cy, poly_morph, p_angs, p_rads):
    """形变6：多边形身体变形。
    查角度→半径查找表得到多边形半径，在圆顶点与多边形顶点间径向混合。
    poly_morph=0 纯圆，poly_morph=1 纯多边形。"""
    if poly_morph <= 0.0:
        return x, y
    pr = _interp_angle(p_angs, p_rads, a)
    ca, sa = math.cos(a), math.sin(a)
    px = cx + ca * pr
    py = cy + sa * pr
    return (x + (px - x) * poly_morph,
            y + (py - y) * poly_morph)


def _deform_membrane(x, y, a, ca, sa, ctx, cfg):
    """形变7：膜变形（凸起/凹陷）。
    沿 deform_angle 方向的双峰 cos 分布（宽峰+窄峰加权），幅度 deform。
    deform>0 凸起，deform<0 凹陷。在所有形变之后沿径向施加。"""
    if abs(ctx.deform) <= cfg.morph_threshold:
        return x, y
    d = angle_diff(a, ctx.deform_angle)
    prof = (cfg.deform_profile_w1 * max(0.0, math.cos(d)) ** cfg.deform_profile_exp1
            + cfg.deform_profile_w2 * max(0.0, math.cos(d)) ** cfg.deform_profile_exp2)
    return (x + ca * prof * ctx.deform,
            y + sa * prof * ctx.deform)


def _deform_wander_waves(x, y, a, ca, sa, wwaves, wfront_ang, wwave_amp, cfg):
    """形变8：漫游边缘行波。
    每个波峰从前方（wfront_ang）沿顺/逆时针传播到后方，phase 0=前方 1=后方。
    高斯角分布（σ=wander_wave_width）+ sin(π·phase) 包络淡入淡出。
    两个波峰（顺/逆时针）同时传播，在所有形变之后最后叠加。"""
    if not wwaves or wwave_amp <= 0.1:
        return x, y
    ww = cfg.wander_wave_width
    for phase in wwaves:
        env = math.sin(math.pi * phase)
        if env < 0.01:
            continue
        for sign in (1.0, -1.0):
            bang = wfront_ang + sign * math.pi * phase
            bd = angle_diff(a, bang)
            bump = math.exp(-(bd * bd) / (2.0 * ww * ww))
            disp = wwave_amp * bump * env
            x += ca * disp
            y += sa * disp
    return x, y


# ============================================================================
# 布尔并集组合引擎（v0.1.10）
# ----------------------------------------------------------------------------
# 设计思路：形状原语各自生成闭合 QPainterPath，通过 QPainterPath.united()
# 做布尔并集，再提取折线、手动封闭、去重、角度重采样，最后交给 smooth_path
# 做二次贝塞尔平滑。避免 v0.1.9.1 广义超椭圆等值线方案的放射状跳变问题。
# ============================================================================

def _polygon_area(pts):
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


def _dedup_points(pts, eps=1e-4):
    """去除相邻过近点和三点共线的中间点，返回化简后的点列。"""
    if len(pts) < 3:
        return list(pts)
    # 第一轮：合并相邻距离 < eps 的点
    out = [pts[0]]
    for p in pts[1:]:
        d = math.hypot(p[0] - out[-1][0], p[1] - out[-1][1])
        if d > eps:
            out.append(p)
    # 如果首尾重合（闭合），去掉尾点
    if len(out) > 1:
        d = math.hypot(out[-1][0] - out[0][0], out[-1][1] - out[0][1])
        if d <= eps:
            out.pop()
    if len(out) < 3:
        return out
    # 第二轮：删除三点共线的中间点（叉积近似为 0）
    result = []
    m = len(out)
    for i in range(m):
        p0 = out[(i - 1) % m]
        p1 = out[i]
        p2 = out[(i + 1) % m]
        cross = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
        # 用边长归一化叉积判断共线，避免长边误删
        e0 = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        e1 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        scale = max(e0 * e1, 1e-12)
        if abs(cross) / scale > 1e-4:
            result.append(p1)
    return result if len(result) >= 3 else out


def prim_tentacle_path(ctx, tc):
    """单个触手的纯梯形闭合 QPainterPath（DEV.md §17.4.5，v0.1.10 重构）。

    平顶在圆外，底部画在圆内深处；与圆做布尔并集后只露出平顶+两腰，
    底部被圆覆盖。未来可替换为任意闭合形状（曲线、分叉等），只需改此函数。

    tc 字段：base_angle（弧度）、tip_dist（锚点距圆心，内部像素）、
             tip_hw（平顶半宽，内部像素）、growth（0~1 伸出进度）、
             base_r（底部距圆心，可选，默认圆内）、
             base_hw（底部半宽，可选，默认 tip_hw*0.6）。
    缺字段用 .get() 默认值，避免 brain/demo 传入不完整 dict 时崩溃。
    """
    growth = tc.get('growth', 0.0)
    if growth <= 0.001:
        return None
    cx, cy, R = ctx.cx, ctx.cy, ctx.R
    tip_dist = tc.get('tip_dist', R * 2.0)
    tip_hw = tc.get('tip_hw', R * 0.15)
    theta = tc.get('base_angle', 0.0) % (2.0 * math.pi)

    eff = R + (tip_dist - R) * growth
    dx, dy = math.cos(theta), math.sin(theta)   # 径向单位向量
    px, py = -dy, dx                             # 垂直方向

    # 平顶两端
    ax, ay = cx + eff * dx, cy + eff * dy
    top_l = (ax + tip_hw * px, ay + tip_hw * py)
    top_r = (ax - tip_hw * px, ay - tip_hw * py)

    # 底部两端（默认在圆内被并集覆盖；可通过 base_r/base_hw 自定义）
    base_r = tc.get('base_r', min(eff * 0.3, R * 0.5))
    base_hw = tc.get('base_hw', tip_hw * 0.6)
    bx, by = cx + base_r * dx, cy + base_r * dy
    bot_r = (bx - base_hw * px, by - base_hw * py)
    bot_l = (bx + base_hw * px, by + base_hw * py)

    path = QPainterPath()
    path.moveTo(top_l[0], top_l[1])
    path.lineTo(top_r[0], top_r[1])
    path.lineTo(bot_r[0], bot_r[1])
    path.lineTo(bot_l[0], bot_l[1])
    path.closeSubpath()
    return path


def prim_circle_path(cx, cy, r, segments=48):
    """圆形闭合 QPainterPath（离散 lineTo，用于布尔并集）。"""
    path = QPainterPath()
    for i in range(segments + 1):
        a = (i / segments) * 2.0 * math.pi
        x = cx + r * math.cos(a)
        y = cy + r * math.sin(a)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


def prim_rect_path(cx, cy, hw, hh, angle=0.0):
    """矩形闭合 QPainterPath（可旋转）。hw/hh 为半宽/半高，angle 为弧度。"""
    corners = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    ca, sa = math.cos(angle), math.sin(angle)
    path = QPainterPath()
    for i, (dx, dy) in enumerate(corners):
        x = cx + dx * ca - dy * sa
        y = cy + dx * sa + dy * ca
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


def _build_extra_paths(ctx):
    """从 ctx.extra_shapes 构造附加形状 QPainterPath 列表。

    schema: [{'type': 'circle', 'cx', 'cy', 'r'} 或
             {'type': 'rect', 'cx', 'cy', 'hw', 'hh', 'angle'(可选)}]
    附加形状与基底+触手一起做布尔并集（哑铃、耳朵等组合形状）。
    """
    paths = []
    for s in (getattr(ctx, 'extra_shapes', None) or ()):
        stype = s.get('type', '')
        if stype == 'circle':
            paths.append(prim_circle_path(s['cx'], s['cy'], s['r']))
        elif stype == 'rect':
            paths.append(prim_rect_path(
                s['cx'], s['cy'], s['hw'], s['hh'], s.get('angle', 0.0)))
    return paths


def _union_paths(base_path, addon_paths):
    """布尔并集 + 后处理：united → 提取最大子路径 → 手动封闭 → 去重。

    返回单一闭合折线点列 [(x,y), ...]。并集失败或结果为空时返回空列表。
    """
    result = base_path
    for ap in addon_paths:
        if ap is not None:
            result = result.united(ap)

    # toSubpathPolygons 自动把贝塞尔曲线拆成折线（Qt 默认精度）
    polys = result.toSubpathPolygons()
    if not polys:
        return []

    # 取面积最大的子路径（丢弃触手 growth 很小时产生的孤立小环）
    biggest = max(polys, key=lambda p: abs(_polygon_area([(pt.x(), pt.y()) for pt in p])))
    pts = [(pt.x(), pt.y()) for pt in biggest]

    if len(pts) < 3:
        return []

    # 手动封闭：首尾距离 > eps 则补一条线段
    d = math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1])
    if d > 1e-6:
        pts.append(pts[0])

    return _dedup_points(pts)


def _resample_by_angle(pts, cx, cy, n):
    """对闭合折线按 n 个均匀角度重采样。

    从 (cx,cy) 出发沿每个角度射线与轮廓求交，取最近正交点，
    输出按角度 0→2π 均匀排列的点列。要求轮廓为星形（每个角度唯一交点），
    史莱姆"圆+向外凸起"的形状满足此条件。
    """
    m = len(pts)
    if m < 3:
        return pts
    result = []
    for i in range(n):
        a = (i / n) * 2.0 * math.pi
        dx, dy = math.cos(a), math.sin(a)
        best_t = None
        for j in range(m):
            p0 = pts[j]
            p1 = pts[(j + 1) % m]
            t = _ray_segment_t(cx, cy, dx, dy, p0, p1)
            if t is not None and (best_t is None or t < best_t):
                best_t = t
        if best_t is None:
            best_t = 1.0  # fallback：理论上不会发生（闭合轮廓必有交点）
        result.append((cx + dx * best_t, cy + dy * best_t))
    return result


def build_combined_body_path(ctx):
    """整合管线：基底形状 → 笛卡尔变换 → 布尔并集 → 表面波动 → 平滑输出。

    与 build_teardrop_path 并列，由 build_body_path 按状态分发。
    管线顺序（DEV.md §10.2 精神，形状构造专用）：
      ① 基底圆 + 径向混合（wander_shape / MENU圆角矩形 / 多边形）
      ② 笛卡尔变换（stretch 拉长 / squash 压扁）
      ③ 布尔并集（圆 ∪ 触手梯形 ∪ 附加形状，QPainterPath.united）
      ④ 后处理（取最大子路径 / 手动封闭 / 去重，在 _union_paths 内完成）
      ⑤ 表面波动（逐点 atan2 角度 + 径向偏移：wake / membrane / wander_waves）
      ⑥ smooth_path 二次贝塞尔平滑输出
    """
    cfg = ctx.cfg
    n = cfg.circle_segments
    cx, cy, R = ctx.cx, ctx.cy, ctx.R

    # ---- 预计算：MENU 圆角矩形参数（帧内不变参数预计算） ----
    morph = 0.0
    rr_hw = rr_hh = rr_s = 0.0
    rr_n = 2.0
    rr_cx = rr_cy = 0.0
    if ctx.state == MENU and hasattr(ctx, 'menu') and ctx.menu is not None:
        morph = ctx.menu.open_amount
        if morph > cfg.morph_threshold:
            rr_hw, rr_hh, _ = ctx.menu.target_size(ctx)
            rr_n = cfg.menu_squircle_n
            rr_s = cfg.menu_corner_size_screen / ctx.S
            rr_cx, rr_cy = ctx.menu.shape_center(ctx)
        else:
            rr_cx, rr_cy = cx, cy

    # ---- 预计算：多边形身体参数 ----
    poly_sides = int(getattr(ctx, 'poly_sides', 0) or 0)
    poly_morph = float(getattr(ctx, 'poly_morph', 0.0) or 0.0)
    if poly_sides >= 3 and poly_morph > cfg.morph_threshold:
        # 本体圆是多边形的内接圆（内切圆=R），多边形在圆外
        inradius = R
        R_poly = inradius / math.cos(math.pi / poly_sides)
        pc_s = inradius * cfg.poly_corner_ratio
        pc_n = cfg.poly_corner_n
        rot = math.pi / poly_sides if poly_sides % 2 == 0 else 0.0
        p_angs, p_rads = _polygon_edge_radii(
            cx, cy, poly_sides, R_poly, pc_s, pc_n, rotation=rot)
    else:
        poly_morph = 0.0
        p_angs = p_rads = None

    # ---- 预计算：漫游台型变形参数 ----
    wshape = float(getattr(ctx, 'wander_shape', 0.0) or 0.0)
    wgeo = None
    if wshape > cfg.morph_threshold:
        wdx = float(getattr(ctx, 'wander_dir_x', 0.0) or 0.0)
        wdy = float(getattr(ctx, 'wander_dir_y', 0.0) or 0.0)
        wdn = math.hypot(wdx, wdy)
        if wdn > 1e-6:
            wdx, wdy = wdx / wdn, wdy / wdn
            tip_d = cfg.wander_shape_tip_dist * R
            hw = cfg.wander_shape_tip_hw * R
            wgeo = _teardrop_geometry(
                cx, cy, R,
                cx - wdx * tip_d, cy - wdy * tip_d,
                hw, cfg.wander_shape_corner_ratio,
                cfg.wander_shape_corner_n,
                cfg.teardrop_arc_segments, 0.0, 1.0)

    # ---- 预计算：漫游行波参数 ----
    wwaves = getattr(ctx, 'wander_waves', None)
    wwave_amp = cfg.wander_wave_amp
    wfront_ang = 0.0
    if wwaves and wwave_amp > 0.1:
        wdx = float(getattr(ctx, 'wander_dir_x', 0.0) or 0.0)
        wdy = float(getattr(ctx, 'wander_dir_y', 0.0) or 0.0)
        if math.hypot(wdx, wdy) > 1e-6:
            wfront_ang = math.atan2(wdy, wdx)
        else:
            wwaves = None

    # ===== ① 基底圆 + 径向混合 =====
    base_pts = []
    for i in range(n):
        a = (i / n) * 2.0 * math.pi
        r = R
        r = _deform_wander_shape(a, r, cx, cy, wgeo, wshape)
        x = cx + math.cos(a) * r
        y = cy + math.sin(a) * r
        x, y = _deform_menu_morph(x, y, a, morph, rr_cx, rr_cy,
                                   rr_hw, rr_hh, rr_s, rr_n, cfg)
        x, y = _deform_poly(x, y, a, cx, cy, poly_morph, p_angs, p_rads)
        base_pts.append((x, y))

    # ===== ② 笛卡尔变换 =====
    base_pts = [_deform_stretch(x, y, cx, cy, ctx, cfg) for x, y in base_pts]
    base_pts = [_deform_squash(x, y, cx, cy, ctx, cfg) for x, y in base_pts]

    # ===== ③ 布尔并集（圆 ∪ 触手梯形 ∪ 附加形状） =====
    base_path = smooth_path(base_pts)
    addon_paths = []
    for tc in (getattr(ctx, 'tentacles', None) or ()):
        tp = prim_tentacle_path(ctx, tc)
        if tp is not None:
            addon_paths.append(tp)
    addon_paths.extend(_build_extra_paths(ctx))
    combined_pts = _union_paths(base_path, addon_paths)

    # 并集失败时 fallback：跳过触手，直接用基底点列
    if len(combined_pts) < 3:
        combined_pts = base_pts

    # ===== ⑤ 表面波动（逐点沿角度径向偏移，支持非星形轮廓） =====
    # 不做角度重采样：并集后的点列直接逐点计算 atan2 角度并沿径向偏移，
    # 这样哑铃等非星形轮廓（从圆心不可见的部分）不会丢失。
    final_pts = []
    for x, y in combined_pts:
        a = math.atan2(y - cy, x - cx)
        r = math.hypot(x - cx, y - cy)
        r = _deform_wake(a, r, ctx, cfg)
        ca, sa = math.cos(a), math.sin(a)
        x, y = cx + ca * r, cy + sa * r
        x, y = _deform_membrane(x, y, a, ca, sa, ctx, cfg)
        x, y = _deform_wander_waves(x, y, a, ca, sa, wwaves,
                                     wfront_ang, wwave_amp, cfg)
        final_pts.append((x, y))

    # ===== ⑥ 输出 =====
    return smooth_path(final_pts)
