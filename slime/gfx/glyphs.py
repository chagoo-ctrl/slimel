"""具名语义图元库 + 注册表（Layer0，F6：只建库，本阶段不接线）。

每个图元是**零 ctx、无状态**的纯函数：给定一个目标矩形 ``QRectF``，返回
落在该矩形内的 ``QPainterPath``。图元只描述几何、不决定颜色/描边，颜色与
笔刷由调用方（ui 主题/menu_paint）给定，做到「换主题即换外观」。

内置：disc / ring / squircle / check / chevron_right / arrow_left /
toggle_dot，以及独立于大身体外边缘的 **slime 迷你史莱姆**（圆身 ∪ 顶部凸起，
圆度 roundness / 饱满度 plumpness 参数化，单条闭合路径、无需布尔并集）。

注册表 :data:`GLYPHS` 供未来按名字取图元（主题可声明 leading/trailing 图元名），
``build_glyph(name, rect, **params)`` 是统一入口；未知名抛 KeyError。
"""
from __future__ import annotations

import math
from typing import Callable, Dict

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainterPath

from .primitives import (prim_circle_path, squircle_path, polygon_path)

GlyphFn = Callable[..., QPainterPath]


def _metrics(rect: QRectF) -> tuple:
    """返回 (cx, cy, unit)：中心与「可容纳的最大单位半径」=min(半宽,半高)。"""
    return rect.center().x(), rect.center().y(), min(rect.width(), rect.height()) / 2.0


def glyph_disc(rect: QRectF, ratio: float = 1.0) -> QPainterPath:
    """实心圆盘（内切于矩形，``ratio`` 相对单位半径缩放）。"""
    cx, cy, u = _metrics(rect)
    return prim_circle_path(cx, cy, u * ratio, segments=40)


def glyph_ring(rect: QRectF, thickness_ratio: float = 0.28) -> QPainterPath:
    """圆环：外圆挖内圆（OddEvenFill 成环），``thickness_ratio`` 为环厚占外半径比。"""
    cx, cy, u = _metrics(rect)
    t = max(0.02, min(0.98, thickness_ratio))
    outer = prim_circle_path(cx, cy, u, segments=40)
    inner = prim_circle_path(cx, cy, u * (1.0 - t), segments=40)
    outer.addPath(inner)
    outer.setFillRule(Qt.OddEvenFill)
    return outer


def glyph_squircle(rect: QRectF, n: float = 4.0) -> QPainterPath:
    """超椭圆方糖（n=4 为菜单同款 squircle）。"""
    cx, cy, _ = _metrics(rect)
    return squircle_path(cx, cy, rect.width() / 2.0, rect.height() / 2.0,
                         n=n, seg_per_side=12)


def glyph_check(rect: QRectF) -> QPainterPath:
    """对勾 ✓（开放折线，调用方用圆角笔 stroke）。"""
    x0, y0, w, h = rect.left(), rect.top(), rect.width(), rect.height()
    pts = [(x0 + w * 0.22, y0 + h * 0.54),
           (x0 + w * 0.42, y0 + h * 0.72),
           (x0 + w * 0.80, y0 + h * 0.28)]
    return polygon_path(pts, close=False)


def glyph_chevron_right(rect: QRectF) -> QPainterPath:
    """右尖括号 ›（开放两段折线）。"""
    x0, y0, w, h = rect.left(), rect.top(), rect.width(), rect.height()
    pts = [(x0 + w * 0.32, y0 + h * 0.24),
           (x0 + w * 0.68, y0 + h * 0.50),
           (x0 + w * 0.32, y0 + h * 0.76)]
    return polygon_path(pts, close=False)


def glyph_arrow_left(rect: QRectF) -> QPainterPath:
    """左箭头 ←（左侧尖 + 两段翼 + 水平杆，开放路径供 stroke）。"""
    x0, y0, w, h = rect.left(), rect.top(), rect.width(), rect.height()
    midy = y0 + h * 0.5
    tipx = x0 + w * 0.18
    path = QPainterPath()
    # 箭头头部 V
    path.moveTo(tipx, midy)
    path.lineTo(x0 + w * 0.50, y0 + h * 0.24)
    path.moveTo(tipx, midy)
    path.lineTo(x0 + w * 0.50, y0 + h * 0.76)
    # 水平杆
    path.moveTo(tipx, midy)
    path.lineTo(x0 + w * 0.84, midy)
    return path


def glyph_toggle_dot(rect: QRectF, ratio: float = 0.42) -> QPainterPath:
    """开关小圆点（语义图元，尺寸小于 disc，用于 trailing 开关指示）。"""
    return glyph_disc(rect, ratio=ratio)


def glyph_slime(rect: QRectF, plumpness: float = 0.35,
                bump_width: float = 0.5, roundness: float = 2.0,
                segments: int = 64) -> QPainterPath:
    """迷你史莱姆剪影（单条闭合路径，独立于大身体 build_body_path）。

    在超椭圆（``roundness``=2 即圆）轮廓上，朝正上方叠加一个高斯凸起，
    等价「圆身 ∪ 顶部凸起」但无需布尔并集：
    - ``plumpness``：凸起相对半径的高度（0=纯圆身，越大越饱满凸起）；
    - ``bump_width``：凸起角宽度（高斯 σ，单位为弧度半宽系数）；
    - ``roundness``：基底超椭圆幂次（2=圆，>2 更方）。
    """
    cx = rect.center().x()
    cy = rect.center().y()
    p = max(0.0, plumpness)
    # 基底内缩 1/(1+plumpness)：顶部凸起峰值恰好落在矩形边缘、整体不越界
    fit = 1.0 / (1.0 + p)
    hw = rect.width() / 2.0 * fit
    hh = rect.height() / 2.0 * fit
    sigma = max(1e-3, bump_width)
    path = QPainterPath()
    top = -math.pi / 2.0  # 屏幕坐标 y 向下，顶部对应角度 -π/2
    for i in range(segments + 1):
        t = (i / segments) * 2.0 * math.pi
        # 基底超椭圆半径分量
        ct, st = math.cos(t), math.sin(t)
        bx = hw * math.copysign(abs(ct) ** (2.0 / max(1.0, roundness)), ct)
        by = hh * math.copysign(abs(st) ** (2.0 / max(1.0, roundness)), st)
        # 顶部高斯凸起（角距离以余弦表达，t=top 时 d2=0 达到峰值）
        ang_diff = (t - top + math.pi) % (2.0 * math.pi) - math.pi
        bump = 1.0 + p * math.exp(-(ang_diff * ang_diff) / (2.0 * sigma * sigma))
        x = cx + bx * bump
        y = cy + by * bump
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


#: 图元名 → 构造函数注册表（新增图元在此登记即可被主题按名引用）
GLYPHS: Dict[str, GlyphFn] = {
    "disc": glyph_disc,
    "ring": glyph_ring,
    "squircle": glyph_squircle,
    "check": glyph_check,
    "chevron_right": glyph_chevron_right,
    "arrow_left": glyph_arrow_left,
    "toggle_dot": glyph_toggle_dot,
    "slime": glyph_slime,
}


def build_glyph(name: str, rect: QRectF, **params) -> QPainterPath:
    """按注册表名字构造图元路径；未知名抛 KeyError（便于主题期早失败）。"""
    if name not in GLYPHS:
        raise KeyError(f"未知图元：{name!r}，已注册：{sorted(GLYPHS)}")
    return GLYPHS[name](rect, **params)
