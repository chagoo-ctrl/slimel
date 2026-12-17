"""零 ctx 路径原语（Layer0，只依赖 Qt 的 QtCore/QtGui）。

这里集中「给定几何参数 → QPainterPath」的最底层构造函数：
- 不读 ctx、不读 config、无动画时钟、无可变状态；
- 离散 ``lineTo`` 折线（与布尔并集 :func:`slime.shapes.boolean._union_paths`
  的 ``toSubpathPolygons`` 提取兼容，也贴合内部低分辨率像素风）；
- 坐标尺度无关：调用方传内部像素或屏幕像素均可。

历史：``prim_circle_path / prim_rect_path`` 于 F1 从
``slime/shapes/boolean.py`` 原样迁入（原位保留 re-export，外部 import 不变）；
``rounded_rect / squircle / regular_polygon / triangle`` 为 F1.2 新增，
供 gfx.glyphs 与未来界面/图元统一复用。
"""
from __future__ import annotations

import math
from typing import Sequence, Tuple

from PySide6.QtGui import QPainterPath

Point = Tuple[float, float]


def prim_circle_path(cx: float, cy: float, r: float, segments: int = 48) -> QPainterPath:
    """圆形闭合 QPainterPath（离散 lineTo，用于布尔并集/像素绘制）。"""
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


def prim_rect_path(cx: float, cy: float, hw: float, hh: float, angle: float = 0.0) -> QPainterPath:
    """矩形闭合 QPainterPath（可绕中心旋转）。hw/hh 为半宽/半高，angle 为弧度。"""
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


def rounded_rect_path(cx: float, cy: float, hw: float, hh: float,
                      radius: float, angle: float = 0.0,
                      seg: int = 6) -> QPainterPath:
    """轴对齐圆角矩形闭合路径（可绕中心旋转 ``angle`` 弧度）。

    ``radius`` 为圆角半径，自动钳制到不超过半宽/半高；四个圆角用离散折线
    （每角 ``seg`` 段）逼近 90° 圆弧，直边保留——与项目超椭圆圆角同一审美。
    """
    r = max(0.0, min(radius, hw, hh))
    ca, sa = math.cos(angle), math.sin(angle)

    def out(x: float, y: float) -> Point:
        return cx + x * ca - y * sa, cy + x * sa + y * ca

    # 四角圆心（局部坐标，矩形中心为原点）
    centers = ((hw - r, -hh + r), (hw - r, hh - r),
               (-hw + r, hh - r), (-hw + r, -hh + r))
    # 每段圆弧的起止角（右上→右下→左下→左上，顺时针，y 向下）
    spans = ((-math.pi / 2, 0.0), (0.0, math.pi / 2),
             (math.pi / 2, math.pi), (math.pi, math.pi * 1.5))
    path = QPainterPath()
    first = True
    for (ccx, ccy), (a0, a1) in zip(centers, spans):
        for i in range(seg + 1):
            t = i / seg
            a = a0 + (a1 - a0) * t
            x = ccx + r * math.cos(a)
            y = ccy + r * math.sin(a)
            px, py = out(x, y)
            if first:
                path.moveTo(px, py)
                first = False
            else:
                path.lineTo(px, py)
    path.closeSubpath()
    return path


def regular_polygon_path(cx: float, cy: float, r: float, sides: int,
                         rotation: float = 0.0) -> QPainterPath:
    """正多边形闭合路径（离散 lineTo）。``rotation`` 为首个顶点的起始角（弧度）。"""
    sides = max(3, int(sides))
    path = QPainterPath()
    for i in range(sides + 1):
        a = rotation + (i / sides) * 2.0 * math.pi
        x = cx + r * math.cos(a)
        y = cy + r * math.sin(a)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


def triangle_path(p0: Point, p1: Point, p2: Point) -> QPainterPath:
    """由三个顶点构造三角形闭合路径（最通用形式，供箭头/V 形/指示符复用）。"""
    path = QPainterPath()
    path.moveTo(p0[0], p0[1])
    path.lineTo(p1[0], p1[1])
    path.lineTo(p2[0], p2[1])
    path.closeSubpath()
    return path


def squircle_path(cx: float, cy: float, hw: float, hh: float,
                  n: float = 4.0, seg_per_side: int = 16,
                  rotation: float = 0.0) -> QPainterPath:
    """超椭圆（squircle/Lamé）闭合路径：``|x/hw|^n + |y/hh|^n = 1``。

    n=2 为椭圆、n=4 为菜单同款 squircle、n→∞ 趋近矩形。四个象限各采样
    ``seg_per_side`` 段；``rotation`` 为整体绕中心旋转角（弧度）。
    """
    n = max(1.0, float(n))
    ca, sa = math.cos(rotation), math.sin(rotation)
    total = seg_per_side * 4
    path = QPainterPath()
    for i in range(total + 1):
        # 参数角 t 沿整周；用符号保持象限，pow 求超椭圆半径分量
        t = (i / total) * 2.0 * math.pi
        ct, st = math.cos(t), math.sin(t)
        x = hw * math.copysign(abs(ct) ** (2.0 / n), ct)
        y = hh * math.copysign(abs(st) ** (2.0 / n), st)
        rx = cx + x * ca - y * sa
        ry = cy + x * sa + y * ca
        if i == 0:
            path.moveTo(rx, ry)
        else:
            path.lineTo(rx, ry)
    path.closeSubpath()
    return path


def polygon_path(points: Sequence[Point], close: bool = True) -> QPainterPath:
    """任意点列折线/闭合路径（离散 lineTo）。点为空时返回空路径。"""
    path = QPainterPath()
    for i, (x, y) in enumerate(points):
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    if close and not path.isEmpty():
        path.closeSubpath()
    return path
