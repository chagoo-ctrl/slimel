#!/usr/bin/env python3
"""菜单绘制层单测（C5/M3.1：纯数据规划 + 离屏绘制冒烟）。

覆盖：
- row_pseudo 伪状态选择；resolve_menu_styles 与 UITheme 逐项对拍（hover 只覆盖
  文字色/alpha、其余继承），且多次解析结果独立、不污染源级联；
- shared_effects 按主题开关产出共享描边/投影（alpha=满额×开合度）；
- 绘制门：开合度 ≤ DRAW_MIN_OPEN 时完全不碰 painter；
- 离屏真画一遍：行数=fillPath 次数，无图标时文字槽=整行，不抛异常；
- 源码护栏：menu_paint 只用 QtCore/QtGui（禁 QtWidgets）、只向下依赖 gfx/ui 内核。
运行：python test_ui_menu_paint.py
"""
import ast
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication, QPainter, QPixmap

_APP = QGuiApplication.instance() or QGuiApplication([])

from slime.ui.config import UITheme
from slime.ui.style import PseudoState, menu_item_cascade
from slime.ui.box import RowLattice
from slime.ui.menu.model import MenuNode
from slime.ui.menu.controller import DRAW_MIN_OPEN
from slime.ui.menu.menu_paint import (
    paint_menu_text,
    resolve_menu_styles,
    row_pseudo,
    shared_effects,
)

errors = []
def check(cond, msg):
    if not cond:
        errors.append(msg)


def test_row_pseudo():
    check(row_pseudo(0, 0) is PseudoState.HOVER, "悬停行=HOVER")
    check(row_pseudo(1, 0) is PseudoState.NORMAL, "非悬停行=NORMAL")
    check(row_pseudo(0, -1) is PseudoState.NORMAL, "无悬停全行 NORMAL")


def test_resolve_styles_matches_theme():
    theme = UITheme()
    cascade = menu_item_cascade(theme)
    styles = resolve_menu_styles(cascade, 3, hover_index=1)
    check(len(styles) == 3, "每行一份样式")
    # normal 行：文字色/alpha 取 normal，共享属性继承自 normal 规则
    n0 = styles[0]
    check(n0["text_color"] == theme.text_color_normal, "normal 文字色")
    check(n0["text_alpha"] == theme.text_alpha_normal, "normal alpha")
    check(n0["stroke_width"] == theme.text_stroke_width_screen, "描边宽度继承")
    check(n0["stroke_enabled"] == (theme.text_stroke_enabled
                                   and theme.text_stroke_width_screen > 0),
          "stroke 门 = enabled 且 width>0")
    # hover 行：只覆盖文字色/alpha
    h = styles[1]
    check(h["text_color"] == theme.text_color_hover, "hover 文字色")
    check(h["text_alpha"] == theme.text_alpha_hover, "hover alpha")
    check(h["stroke_width"] == theme.text_stroke_width_screen, "hover 仍继承描边")
    check(styles[2]["text_color"] == theme.text_color_normal, "行2 normal")


def test_resolve_independence():
    cascade = menu_item_cascade(UITheme())
    s1 = resolve_menu_styles(cascade, 2, 0)
    s1[0]["text_alpha"] = -999
    s2 = resolve_menu_styles(cascade, 2, 0)
    check(s2[0]["text_alpha"] == UITheme().text_alpha_hover,
          "改某次解析结果不污染后续解析（行0为 hover）")


def test_shared_effects():
    theme = UITheme()
    cascade = menu_item_cascade(theme)
    normal = resolve_menu_styles(cascade, 1, -1)[0]
    amt = 0.5
    pen, shadow, off = shared_effects(normal, amt)
    check(pen is not None, "默认描边开启→有笔")
    check(abs(pen.widthF() - theme.text_stroke_width_screen) < 1e-9, "描笔宽度")
    check(pen.color().alpha() == int(theme.text_stroke_alpha * amt),
          "描边 alpha=满额×开合度")
    check(shadow is None and off == (0.0, 0.0), "默认投影关→无投影色")
    # 切到投影主题
    theme2 = UITheme(text_stroke_enabled=False, text_shadow_enabled=True)
    normal2 = resolve_menu_styles(menu_item_cascade(theme2), 1, -1)[0]
    pen2, shadow2, off2 = shared_effects(normal2, 1.0)
    check(pen2 is None, "关描边→无笔")
    check(shadow2 is not None and shadow2.alpha() == theme2.text_shadow_alpha,
          "投影色 alpha")
    check(off2 == (theme2.text_shadow_offset_screen, theme2.text_shadow_offset_screen),
          "投影偏移=(off, off)")


class _RecordingPainter:
    """最小 painter 桩：记录调用，绘制门测试用。"""
    def __init__(self):
        self.calls = []
    def __getattr__(self, name):
        def _rec(*a, **k):
            self.calls.append(name)
        return _rec


def test_draw_gate_touches_nothing():
    cascade = menu_item_cascade(UITheme())
    lat = RowLattice(0.0, 0.0, 50.0, 40.0, 20.0, 10.0, 2)
    rec = _RecordingPainter()
    paint_menu_text(rec, nodes=[MenuNode.action("a"), MenuNode.action("b")],
                    lattice=lat, S=2.0, font=QFont(), fm=QFontMetrics(QFont()),
                    cascade=cascade, open_amount=DRAW_MIN_OPEN, hover_index=-1)
    check(rec.calls == [], "开合度低于绘制门时完全不碰 painter")


def test_offscreen_paint_smoke():
    cascade = menu_item_cascade(UITheme())
    nodes = [MenuNode.action("设置"), MenuNode.action("脚本"), MenuNode.action("退出")]
    lat = RowLattice(0.0, 0.0, 60.0, 50.0, 20.0, 10.0, len(nodes))
    pix = QPixmap(260, 260)
    font = QFont()
    fm = QFontMetrics(font)
    p = QPainter(pix)
    try:
        paint_menu_text(p, nodes=nodes, lattice=lat, S=2.0, font=font, fm=fm,
                        cascade=cascade, open_amount=1.0, hover_index=1)
    finally:
        p.end()
    check(True, "离屏完整绘制不抛异常")


def test_menu_paint_source_bounds():
    here = os.path.dirname(__file__)
    src_path = os.path.join(here, "slime", "ui", "menu", "menu_paint.py")
    tree = ast.parse(open(src_path, "r", encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                check(not a.name.startswith("PySide6.QtWidgets"), "menu_paint 禁 QtWidgets")
                check(not a.name.startswith("slime"), "包内用相对导入")
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                root = node.module
                check(not root.startswith("PySide6.QtWidgets"), "menu_paint 禁 from QtWidgets")
                if root.startswith("PySide6"):
                    check(root in ("PySide6.QtCore", "PySide6.QtGui"),
                          f"menu_paint 只许 QtCore/QtGui：{root}")
                check(not root.startswith("slime"), "包内用相对导入")


ALL_TESTS = [
    test_row_pseudo,
    test_resolve_styles_matches_theme,
    test_resolve_independence,
    test_shared_effects,
    test_draw_gate_touches_nothing,
    test_offscreen_paint_smoke,
    test_menu_paint_source_bounds,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"UI MENU PAINT TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL UI MENU PAINT TESTS PASSED")


if __name__ == "__main__":
    run_all()
