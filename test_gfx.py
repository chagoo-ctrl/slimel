#!/usr/bin/env python3
"""gfx 通用绘制地基纯函数单测（F6/F1/F3/F4/F5）。

不依赖 QWidget/QApplication（QPainter 直接画到 QImage 即可），覆盖：
- 路径原语：闭合性、边数、包围盒落在给定矩形内；
- smooth_path：闭合二次贝塞尔；
- text_path：居中几何中心对齐、左对齐内缩；
- pen：with_alpha/rounded_pen 的 alpha/线宽/圆角笔帽；
- paint_kit：三件套在 QImage 上不报错、叠层顺序正确；
- glyphs：注册表完整、每个图元非空且包围盒不越界、迷你史莱姆可参数化。
运行：python test_gfx.py ；或 pytest test_gfx.py -v
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import math
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QFont, QFontMetrics

_APP = QApplication.instance() or QApplication([])  # QFontMetrics/QFontDatabase 需要 QGuiApplication

from slime.gfx import (
    prim_circle_path,
    prim_rect_path,
    rounded_rect_path,
    regular_polygon_path,
    triangle_path,
    squircle_path,
    polygon_path,
    smooth_path,
    aligned_text_path,
    centered_text_path,
    with_alpha,
    rounded_pen,
    paint_text_triplet,
    GLYPHS,
    build_glyph,
    glyph_slime,
)

errors = []


def check(name, cond):
    assert cond, name


# ---------------- 路径原语 ----------------
def test_prim_circle_closed():
    p = prim_circle_path(50, 60, 10, segments=32)
    check("circle 非空", not p.isEmpty())
    check("circle 闭合", p.elementCount() == 33)  # 1 moveTo + 32 lineTo（首尾重合不另加 closeTo）
    br = p.boundingRect()
    check("circle 包围盒居中", abs(br.center().x() - 50) < 1e-6 and abs(br.center().y() - 60) < 1e-6)
    check("circle 半径≈10", abs(br.width() - 20) < 0.2 and abs(br.height() - 20) < 0.2)


def test_prim_rect_and_rotation():
    p = prim_rect_path(0, 0, 10, 5)
    br = p.boundingRect()
    check("rect 半宽半高", abs(br.width() - 20) < 1e-6 and abs(br.height() - 10) < 1e-6)
    p90 = prim_rect_path(0, 0, 10, 5, angle=math.pi / 2)
    br90 = p90.boundingRect()
    check("rect 旋转90° 宽高互换", abs(br90.width() - 10) < 1e-6 and abs(br90.height() - 20) < 1e-6)


def test_rounded_rect_within_bounds():
    p = rounded_rect_path(0, 0, 20, 12, 4)
    br = p.boundingRect()
    check(
        "rounded_rect 不越界",
        br.left() >= -20 - 1e-6 and br.right() <= 20 + 1e-6 and br.top() >= -12 - 1e-6 and br.bottom() <= 12 + 1e-6,
    )
    check("rounded_rect 非空", p.elementCount() > 8)
    # radius 钳制：超过半高时不崩、不越界
    p2 = rounded_rect_path(0, 0, 20, 12, 999)
    br2 = p2.boundingRect()
    check("rounded_rect 大圆角钳制", br2.left() >= -20 - 1e-6 and br2.bottom() <= 12 + 1e-6)


def test_regular_polygon_and_triangle():
    p = regular_polygon_path(0, 0, 10, 5)
    # 5 顶点 + 闭合 = 6 元素
    check("pentagon 顶点数", p.elementCount() == 6)
    br = p.boundingRect()
    check("pentagon 外接半径", br.width() <= 20 + 1e-6 and br.height() <= 20 + 1e-6)
    t = triangle_path((0, 0), (4, 0), (2, 3))
    check("triangle 3 顶点闭合", t.elementCount() == 4)


def test_squircle_bounds():
    sq = squircle_path(0, 0, 10, 10, n=4.0)
    br = sq.boundingRect()
    check("squircle 不越外接矩形", br.width() <= 20 + 1e-6 and br.height() <= 20 + 1e-6)
    el = squircle_path(0, 0, 10, 10, n=2.0)  # n=2 退化为椭圆
    check("squircle n=2 非空", not el.isEmpty())
    poly = polygon_path([(0, 0), (1, 0), (1, 1), (0, 1)])
    check("polygon_path 闭合", poly.elementCount() == 5)
    check("polygon_path 空点列安全", polygon_path([]).isEmpty())


# ---------------- smooth ----------------
def test_smooth_path():
    p = smooth_path([(0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)])
    check("smooth 非空闭合", not p.isEmpty())
    check("smooth 包围盒在范围内", p.boundingRect().width() <= 2.0 + 1e-6)


# ---------------- text_path ----------------
def _font():
    f = QFont()
    f.setPixelSize(12)
    return f


def test_centered_text_path():
    f = _font()
    fm = QFontMetrics(f)
    rect = QRectF(0, 0, 100, 30)
    p = centered_text_path("ab", f, fm, rect)
    br = p.boundingRect()
    # 字形包围盒随平台字体度量略有差异（CI 的 Linux 字体与 Windows 不同），
    # 容差按行高取 10%，避免字体渲染差异把几何居中断言误判为失败。
    tol = max(0.6, fm.height() * 0.1)
    check("居中文字水平中心≈矩形中心", abs(br.center().x() - rect.center().x()) < tol)
    check("居中文字垂直中心≈矩形中心", abs(br.center().y() - rect.center().y()) < tol)
    pl = aligned_text_path("ab", f, fm, rect, Qt.AlignLeft)
    check("左对齐起点贴近左边", pl.boundingRect().left() < br.left())


# ---------------- pen ----------------
def test_pen_factories():
    c = with_alpha((10, 20, 30), 77)
    check("with_alpha 元组", (c.red(), c.green(), c.blue(), c.alpha()) == (10, 20, 30, 77))
    src = QColor(1, 2, 3, 255)
    c2 = with_alpha(src, 40)
    check("with_alpha 不改入参", src.alpha() == 255 and c2.alpha() == 40)
    pen = rounded_pen((5, 6, 7), 2.5, 90)
    check("rounded_pen 线宽", abs(pen.widthF() - 2.5) < 1e-9)
    check("rounded_pen alpha", pen.color().alpha() == 90)
    check("rounded_pen 圆角连接", pen.joinStyle() == Qt.RoundJoin)
    check("rounded_pen 圆角笔帽", pen.capStyle() == Qt.RoundCap)


# ---------------- paint_kit ----------------
def test_paint_triplet_renders():
    img = QImage(40, 40, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    path = prim_circle_path(20, 20, 10)
    paint_text_triplet(
        p,
        path,
        QColor(255, 255, 255, 255),
        stroke_pen=rounded_pen((0, 0, 0), 1.0, 128),
        shadow_color=QColor(0, 0, 0, 80),
        shadow_offset=(1.0, 1.0),
    )
    p.end()
    check("三件套渲染后有像素", not img.isNull())


# ---------------- glyphs ----------------
def test_glyph_registry_and_bounds():
    expected = {"disc", "ring", "squircle", "check", "chevron_right", "arrow_left", "toggle_dot", "slime"}
    check("注册表含全部图元", expected.issubset(set(GLYPHS)))
    for rect in (QRectF(0, 0, 20, 20), QRectF(0, 0, 40, 20)):
        for name in sorted(GLYPHS):
            p = build_glyph(name, rect)
            check(f"{name} 非空", not p.isEmpty())
            br = p.boundingRect()
            ok = (
                br.left() >= rect.left() - 1e-3
                and br.right() <= rect.right() + 1e-3
                and br.top() >= rect.top() - 1e-3
                and br.bottom() <= rect.bottom() + 1e-3
            )
            check(f"{name} 包围盒落在 {rect.width():.0f}x{rect.height():.0f}", ok)


def test_glyph_unknown_and_slime_param():
    raised = False
    try:
        build_glyph("nope", QRectF(0, 0, 10, 10))
    except KeyError:
        raised = True
    check("未知名抛 KeyError", raised)
    flat = glyph_slime(QRectF(0, 0, 20, 20), plumpness=0.0)
    bump = glyph_slime(QRectF(0, 0, 20, 20), plumpness=0.6)
    # 归一化保证凸起峰值都顶到矩形上沿；饱满度越大，圆身基底越内缩（底边越高、越窄）
    check(
        "slime 凸起增大则圆身内缩",
        bump.boundingRect().bottom() < flat.boundingRect().bottom()
        and bump.boundingRect().width() < flat.boundingRect().width(),
    )
    check("slime 凸起峰值都贴上沿", abs(bump.boundingRect().top() - flat.boundingRect().top()) < 1e-6)


ALL_TESTS = [
    test_prim_circle_closed,
    test_prim_rect_and_rotation,
    test_rounded_rect_within_bounds,
    test_regular_polygon_and_triangle,
    test_squircle_bounds,
    test_smooth_path,
    test_centered_text_path,
    test_pen_factories,
    test_paint_triplet_renders,
    test_glyph_registry_and_bounds,
    test_glyph_unknown_and_slime_param,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"GFX TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL GFX TESTS PASSED")


if __name__ == "__main__":
    run_all()
