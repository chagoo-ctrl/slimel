"""形变函数：9 种独立形变纯函数（原 shapes/deform.py，D1 迁入 behavior/body）。
每种形变是纯函数，接收坐标和参数返回修改后的坐标。
调用顺序由 behavior/body/path.py 的 build_combined_body_path 直白硬编码编排
（基底圆 → 径向混合 → 笛卡尔变换 → 布尔并集 → 表面波动），新增形变只需在本文件
加纯函数并在 path.py 对应阶段插入调用，无需改动 behavior 包之外。
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Tuple
from ...physics import angle_diff
from ...states import STICK, FALL
from ...shapes.geometry import _wander_cap_edge, _rounded_rect_edge, _interp_angle

if TYPE_CHECKING:
    import numpy as np
    from ...config import SlimeConfig
    from slime_ball import SlimeBall


def _deform_wake(a: np.ndarray, r: np.ndarray, ctx: "SlimeBall", cfg: "SlimeConfig") -> np.ndarray:
    """形变1：鼠标在球内划过时的水面尾迹。
    沿 wake_angle 方向的 cos^exponent 分布，幅度 wake_amt，仅修改半径 r。"""
    if ctx.wake_amt <= cfg.wake_amt_threshold:
        return r
    wd = angle_diff(a, ctx.wake_angle)
    return r + max(0.0, math.cos(wd)) ** cfg.wake_exponent * ctx.wake_amt


def _deform_wander_shape(a: np.ndarray, r: np.ndarray, cx: float, cy: float, wgeo: object, wshape: float) -> np.ndarray:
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


def _deform_stretch(x: np.ndarray, y: np.ndarray, cx: float, cy: float, ctx: "SlimeBall", cfg: "SlimeConfig") -> Tuple[np.ndarray, np.ndarray]:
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


def _deform_squash(x: np.ndarray, y: np.ndarray, cx: float, cy: float, ctx: "SlimeBall", cfg: "SlimeConfig") -> Tuple[np.ndarray, np.ndarray]:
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


def _deform_menu_morph(x: np.ndarray, y: np.ndarray, a: np.ndarray, morph: float,
                       rr_cx: float, rr_cy: float, rr_hw: float, rr_hh: float,
                       rr_s: float, rr_n: float, cfg: "SlimeConfig") -> Tuple["np.ndarray", "np.ndarray"]:
    """形变5：MENU 状态圆形→圆角矩形形变。
    沿射线与圆角矩形求交（_rounded_rect_edge），在圆顶点与矩形边缘间径向混合。
    morph=0 纯圆，morph=1 完整圆角矩形。"""
    if morph <= cfg.morph_threshold:
        return x, y
    ca, sa = math.cos(a), math.sin(a)
    rx, ry = _rounded_rect_edge(rr_cx, rr_cy, rr_hw, rr_hh, rr_s, rr_n, ca, sa)
    return (x + (rx - x) * morph,
            y + (ry - y) * morph)


def _deform_poly(x: np.ndarray, y: np.ndarray, a: np.ndarray, cx: float, cy: float,
                 poly_morph: float, p_angs: np.ndarray, p_rads: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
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


def _deform_membrane(x: np.ndarray, y: np.ndarray, a: np.ndarray, ca: np.ndarray,
                     sa: np.ndarray, ctx: "SlimeBall", cfg: "SlimeConfig") -> Tuple[np.ndarray, np.ndarray]:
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


def _deform_wander_waves(x: np.ndarray, y: np.ndarray, a: np.ndarray, ca: np.ndarray, sa: np.ndarray,
                         wwaves: list, wfront_ang: float, wwave_amp: float, cfg: "SlimeConfig") -> Tuple[np.ndarray, np.ndarray]:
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


def _deform_busy_wave(x: np.ndarray, y: np.ndarray, a: np.ndarray, ca: np.ndarray, sa: np.ndarray,
                      strength: float, phase: float, cfg: "SlimeConfig") -> Tuple[np.ndarray, np.ndarray]:
    """形变9：忙碌边缘行波（等待指示，如 pip 安装中）。
    N 个波瓣的正弦行波沿身体闭环边缘传播：屏幕坐标 y 向下、角度 a 增大即
    顺时针，sin(N·a − phase) 在 phase 随时间推进时波峰顺时针跑动，呈驻波般
    的连续起伏。strength(0~1) 控制整体强度，由外部缓入缓出。"""
    if not cfg.busy_wave_enabled or strength <= 0.001:
        return x, y
    lobes = max(1, int(cfg.busy_wave_lobes))
    wave = math.sin(lobes * a - phase)
    disp = cfg.busy_wave_amp * strength * wave
    return x + ca * disp, y + sa * disp
