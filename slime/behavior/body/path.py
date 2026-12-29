"""路径构建入口 + 帧缓存管理（原 shapes/path.py，D1 迁入 behavior/body）。
build_body_path 是对外主入口，按状态分发到水滴或组合轮廓。
帧缓存：物理更新后 begin，渲染后 end（由 slime_ball 的 try/finally 保证释放）。
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtGui import QPainterPath

from ...gfx.smooth import smooth_path
from ...states import FALL, HANG, MENU, RELEASE

if TYPE_CHECKING:
    from slime_ball import SlimeBall
from ...shapes.boolean import _build_extra_paths, _union_paths, prim_tentacle_path
from ...shapes.geometry import _polygon_edge_radii, _teardrop_geometry
from .deform import (
    _deform_busy_wave,
    _deform_membrane,
    _deform_menu_morph,
    _deform_poly,
    _deform_squash,
    _deform_stretch,
    _deform_wake,
    _deform_wander_shape,
    _deform_wander_waves,
)


def build_body_path(ctx: "SlimeBall", use_cache: bool = True) -> QPainterPath:
    """根据当前状态选择水滴或组合轮廓。触手在 build_combined_body_path 中通过布尔并集合并。

    帧缓存：物理更新完成后调用 begin_body_path_cache(ctx) 缓存本帧路径，
    渲染阶段（glow/body/refraction/glass/specular/mirror/lens/eyes 钳制）
    全部复用同一 QPainterPath，避免一帧构造 10+ 次路径。
    鼠标事件中的命中检测在帧间发生，应传 use_cache=False 避免读到上一帧残留。
    """
    if use_cache:
        cached = getattr(ctx, "_body_path_cache", None)
        if cached is not None:
            return cached
    return _build_body_path(ctx)


def begin_body_path_cache(ctx: "SlimeBall") -> QPainterPath:
    """在物理更新完成、渲染开始前调用：构造并缓存本帧 body path。"""
    ctx._body_path_cache = _build_body_path(ctx)
    return ctx._body_path_cache


def end_body_path_cache(ctx: "SlimeBall") -> None:
    """渲染结束后调用：释放本帧缓存路径。"""
    ctx._body_path_cache = None


def _build_body_path(ctx: "SlimeBall") -> QPainterPath:
    """实际构造身体轮廓（build_body_path 的无缓存实现）。"""
    if ctx.state in (HANG, RELEASE, FALL):
        return build_teardrop_path(ctx)
    return build_combined_body_path(ctx)


def build_teardrop_path(ctx: "SlimeBall") -> QPainterPath:
    """圆滑水滴/提起形状：质心 B(body_cx,body_cy)、尖端锚点 A(ax,ay)。
    平顶模式（teardrop_tip_width_screen>0）：A 处是一条垂直于悬挂方向的线段，
    两端点分别对圆作外切线，轮廓 = 远侧圆弧 + 切线段 + 超椭圆圆角 + 平顶线段
    + 超椭圆圆角 + 切线段（台型+圆，DEV.md §17.4.4）。
    平顶宽度为 0 时退化为尖顶（单点两切线）。
    尖端收回时用 smoothstep 平滑收窄平顶，避免「半圆+梯形」突现。
    """
    cfg = ctx.cfg
    geo = _teardrop_geometry(
        ctx.body_cx,
        ctx.body_cy,
        ctx.R,
        ctx.ax,
        ctx.ay,
        cfg.teardrop_tip_width_screen / ctx.S,
        cfg.teardrop_corner_ratio,
        cfg.teardrop_corner_n,
        cfg.teardrop_arc_segments,
        cfg.teardrop_smooth_range,
        cfg.teardrop_min_tip_ratio,
    )
    if geo is None:
        return build_combined_body_path(ctx)
    n_arc = geo["arc_seg"]
    near = geo["a_left"] - geo["a_right"]
    if near < 0:
        near += 2 * math.pi
    span = 2 * math.pi - near
    bx, by, R = geo["bx"], geo["by"], geo["R"]
    ux, uy, vx, vy = geo["ux"], geo["uy"], geo["vx"], geo["vy"]
    path = QPainterPath()
    path.moveTo(geo["T_right"][0], geo["T_right"][1])
    for i in range(1, n_arc + 1):
        a = geo["a_right"] - span * i / n_arc
        path.lineTo(bx + R * (math.cos(a) * ux + math.sin(a) * vx), by + R * (math.cos(a) * uy + math.sin(a) * vy))
    for px, py in geo["cap_pts"]:
        path.lineTo(px, py)
    path.closeSubpath()
    return path


def build_combined_body_path(ctx: "SlimeBall") -> QPainterPath:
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
    if ctx.state == MENU and hasattr(ctx, "active_panel"):
        panel = ctx.active_panel()
        morph = panel.open_amount
        if morph > cfg.morph_threshold:
            rr_hw, rr_hh, _ = panel.display_size(ctx)
            rr_n = cfg.ui.theme.panel_squircle_n
            rr_s = cfg.ui.theme.panel_corner_size_screen / ctx.S
            rr_cx, rr_cy = panel.shape_center(ctx)
        else:
            rr_cx, rr_cy = cx, cy
    # ---- 预计算：多边形身体参数 ----
    poly_sides = int(getattr(ctx, "poly_sides", 0) or 0)
    poly_morph = float(getattr(ctx, "poly_morph", 0.0) or 0.0)
    if poly_sides >= 3 and poly_morph > cfg.morph_threshold:
        # 本体圆是多边形的内接圆（内切圆=R），多边形在圆外
        inradius = R
        R_poly = inradius / math.cos(math.pi / poly_sides)
        pc_s = inradius * cfg.poly_corner_ratio
        pc_n = cfg.poly_corner_n
        rot = math.pi / poly_sides if poly_sides % 2 == 0 else 0.0
        p_angs, p_rads = _polygon_edge_radii(cx, cy, poly_sides, R_poly, pc_s, pc_n, rotation=rot)
    else:
        poly_morph = 0.0
        p_angs = p_rads = None  # type: ignore[assignment]  # 遗留：None/float/int 兼容
    # ---- 预计算：漫游台型变形参数 ----
    wshape = float(getattr(ctx, "wander_shape", 0.0) or 0.0)
    wgeo = None
    if wshape > cfg.morph_threshold:
        wdx = float(getattr(ctx, "wander_dir_x", 0.0) or 0.0)
        wdy = float(getattr(ctx, "wander_dir_y", 0.0) or 0.0)
        wdn = math.hypot(wdx, wdy)
        if wdn > 1e-6:
            wdx, wdy = wdx / wdn, wdy / wdn
            tip_d = cfg.wander_shape_tip_dist * R
            hw = cfg.wander_shape_tip_hw * R
            wgeo = _teardrop_geometry(
                cx,
                cy,
                R,
                cx - wdx * tip_d,
                cy - wdy * tip_d,
                hw,
                cfg.wander_shape_corner_ratio,
                cfg.wander_shape_corner_n,
                cfg.teardrop_arc_segments,
                0.0,
                1.0,
            )
    # ---- 预计算：漫游行波参数 ----
    wwaves = getattr(ctx, "wander_waves", None)
    wwave_amp = cfg.wander_wave_amp
    wfront_ang = 0.0
    if wwaves and wwave_amp > 0.1:
        wdx = float(getattr(ctx, "wander_dir_x", 0.0) or 0.0)
        wdy = float(getattr(ctx, "wander_dir_y", 0.0) or 0.0)
        if math.hypot(wdx, wdy) > 1e-6:
            wfront_ang = math.atan2(wdy, wdx)
        else:
            wwaves = None
    # ---- 预计算：忙碌边缘行波（等待指示，缺省关闭，getattr 兜底）----
    busy_strength = float(getattr(ctx, "busy_wave_strength", 0.0) or 0.0)
    busy_phase = float(getattr(ctx, "busy_wave_phase", 0.0) or 0.0)
    # ===== ① 基底圆 + 径向混合 =====
    base_pts = []
    for i in range(n):
        a = (i / n) * 2.0 * math.pi
        r = R
        r = _deform_wander_shape(a, r, cx, cy, wgeo, wshape)
        x = cx + math.cos(a) * r
        y = cy + math.sin(a) * r
        x, y = _deform_menu_morph(x, y, a, morph, rr_cx, rr_cy, rr_hw, rr_hh, rr_s, rr_n, cfg)
        x, y = _deform_poly(x, y, a, cx, cy, poly_morph, p_angs, p_rads)
        base_pts.append((x, y))
    # ===== ② 笛卡尔变换 =====
    base_pts = [_deform_stretch(x, y, cx, cy, ctx, cfg) for x, y in base_pts]
    base_pts = [_deform_squash(x, y, cx, cy, ctx, cfg) for x, y in base_pts]
    # ===== ③ 布尔并集（圆 ∪ 触手梯形 ∪ 附加形状） =====
    base_path = smooth_path(base_pts)
    addon_paths = []
    for tc in getattr(ctx, "tentacles", None) or ():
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
        x, y = _deform_wander_waves(x, y, a, ca, sa, wwaves, wfront_ang, wwave_amp, cfg)
        x, y = _deform_busy_wave(x, y, a, ca, sa, busy_strength, busy_phase, cfg)
        final_pts.append((x, y))
    # ===== ⑥ 输出 =====
    return smooth_path(final_pts)
