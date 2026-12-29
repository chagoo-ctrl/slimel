"""布尔并集组合引擎 + 形状原语。
通过 QPainterPath.united() 做布尔并集，再提取折线、手动封闭、去重，
最后交给 smooth_path 做二次贝塞尔平滑。
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, List, Optional, Sequence, Tuple

from PySide6.QtGui import QPainterPath

from ..gfx.primitives import prim_circle_path, prim_rect_path

# F1.1：圆形/矩形路径原语下沉到 gfx.primitives（Layer0 通用绘制地基），
# 此处 re-export，保持 `from slime.shapes import prim_circle_path` 等外部引用不变。
from .geometry import _polygon_area

if TYPE_CHECKING:
    from slime_ball import SlimeBall


def _dedup_points(pts: Sequence[Tuple[float, float]], eps: float = 1e-4) -> List[Tuple[float, float]]:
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


def prim_tentacle_path(ctx: "SlimeBall", tc: dict) -> Optional[QPainterPath]:
    """单个触手的纯梯形闭合 QPainterPath（DEV.md §17.4.5，v0.1.10 重构）。
    平顶在圆外，底部画在圆内深处；与圆做布尔并集后只露出平顶+两腰，
    底部被圆覆盖。未来可替换为任意闭合形状（曲线、分叉等），只需改此函数。
    tc 字段：base_angle（弧度）、tip_dist（锚点距圆心，内部像素）、
             tip_hw（平顶半宽，内部像素）、growth（0~1 伸出进度）、
             base_r（底部距圆心，可选，默认圆内）、
             base_hw（底部半宽，可选，默认 tip_hw*0.6）。
    缺字段用 .get() 默认值，避免 brain/demo 传入不完整 dict 时崩溃。
    """
    growth = tc.get("growth", 0.0)
    if growth <= 0.001:
        return None
    cx, cy, R = ctx.cx, ctx.cy, ctx.R
    tip_dist = tc.get("tip_dist", R * 2.0)
    tip_hw = tc.get("tip_hw", R * 0.15)
    theta = tc.get("base_angle", 0.0) % (2.0 * math.pi)
    eff = R + (tip_dist - R) * growth
    dx, dy = math.cos(theta), math.sin(theta)  # 径向单位向量
    px, py = -dy, dx  # 垂直方向
    # 平顶两端
    ax, ay = cx + eff * dx, cy + eff * dy
    top_l = (ax + tip_hw * px, ay + tip_hw * py)
    top_r = (ax - tip_hw * px, ay - tip_hw * py)
    # 底部两端（默认在圆内被并集覆盖；可通过 base_r/base_hw 自定义）
    base_r = tc.get("base_r", min(eff * 0.3, R * 0.5))
    base_hw = tc.get("base_hw", tip_hw * 0.6)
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


def _build_extra_paths(ctx: "SlimeBall") -> List[QPainterPath]:
    """从 ctx.extra_shapes 构造附加形状 QPainterPath 列表。
    schema: [{'type': 'circle', 'cx', 'cy', 'r'} 或
             {'type': 'rect', 'cx', 'cy', 'hw', 'hh', 'angle'(可选)}]
    附加形状与基底+触手一起做布尔并集（哑铃、耳朵等组合形状）。
    """
    paths = []
    for s in getattr(ctx, "extra_shapes", None) or ():
        stype = s.get("type", "")
        if stype == "circle":
            paths.append(prim_circle_path(s["cx"], s["cy"], s["r"]))
        elif stype == "rect":
            paths.append(prim_rect_path(s["cx"], s["cy"], s["hw"], s["hh"], s.get("angle", 0.0)))
    return paths


def _union_paths(base_path: QPainterPath, addon_paths: Sequence[QPainterPath]) -> List[Tuple[float, float]]:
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
    biggest = max(polys, key=lambda p: abs(_polygon_area([(pt.x(), pt.y()) for pt in p])))  # type: ignore[attr-defined]  # QPolygonF 无 __iter__ stub
    pts = [(pt.x(), pt.y()) for pt in biggest]  # type: ignore[attr-defined]  # QPolygonF 无 __iter__ stub
    if len(pts) < 3:
        return []
    # 手动封闭：首尾距离 > eps 则补一条线段
    d = math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1])
    if d > 1e-6:
        pts.append(pts[0])
    return _dedup_points(pts)
