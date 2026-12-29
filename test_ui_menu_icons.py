#!/usr/bin/env python3
"""菜单图标主题单测（C8/C-3：纯数据映射 + 离屏真画 + 热切换/往返）。

覆盖：
- IconTheme.glyphs_for 语义：BACK=arrow_left 前导、SUBMENU=chevron_right 尾随、
  class_='demo'=slime、普通 ACTION 无图标、class_ 优先于 back 默认；
- slot_widths_screen = 图元+间距、无图为 0；
- 主题引用的图元名全部存在于 gfx.glyphs 注册表，开放/闭合分类合法；
- icons.py 零 Qt（AST 护栏）；SlimeMenu 默认 icon_theme=None（默认不启用）；
- 离屏真画：注入 ICON_THEME 后像素与无图标不同（改主题即出图标），且不抛异常；
- 文字主题热切换：两次绘制仅改 UITheme（颜色/加粗/字号）像素即不同（级联逐帧消费）；
- UITheme↔dict 往返保真（本批不做文件读写）。
运行：python test_ui_menu_icons.py
"""

import ast
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import (
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QPainter,
)

_APP = QGuiApplication.instance() or QGuiApplication([])

from slime.gfx.glyphs import GLYPHS
from slime.ui.config import UITheme
from slime.ui.style import menu_item_cascade
from slime.ui.box import RowLattice
from slime.ui.menu.model import MenuKind, MenuNode
from slime.ui.menu.icons import (
    DEFAULT_CLASS_LEADING,
    ICON_THEME,
    OPEN_STROKE_GLYPHS,
    IconTheme,
)
from slime.ui.menu.menu_paint import paint_menu_text

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


def test_glyphs_for_semantics():
    th = IconTheme()
    back = MenuNode.back()
    sub = MenuNode.submenu("子菜单", [])
    leaf = MenuNode.action("普通项")
    demo = MenuNode(MenuKind.ACTION, "演示", class_="demo")
    check(th.glyphs_for(back) == ("arrow_left", None), "返回行前导 arrow_left")
    check(th.glyphs_for(sub) == (None, "chevron_right"), "子菜单尾随 chevron")
    check(th.glyphs_for(leaf) == (None, None), "普通叶子无图标")
    check(th.glyphs_for(demo) == ("slime", None), "demo class 前导 slime")
    check(DEFAULT_CLASS_LEADING["demo"] == "slime", "默认 class 映射")
    # class_ 映射优先于 back 默认；未知 class_ 不落任何图
    th2 = IconTheme(class_leading={"x": "disc"})
    back_x = MenuNode(MenuKind.BACK, "返回", class_="x")
    check(th2.glyphs_for(back_x) == ("disc", None), "class_ 优先于 back 默认")
    unknown = MenuNode(MenuKind.ACTION, "?", class_="nope")
    check(th.glyphs_for(unknown) == (None, None), "未知 class 无图标")
    # 全空主题：什么都不带
    empty = IconTheme(back_leading=None, submenu_trailing=None, class_leading={})
    check(empty.glyphs_for(back) == (None, None), "可配置为全空主题")


def test_slot_widths():
    th = IconTheme(glyph_size_screen=10.0, glyph_gap_screen=4.0)
    unit = 14.0
    lw, tw = th.slot_widths_screen(MenuNode.back())
    check(abs(lw - unit) < 1e-9 and tw == 0.0, "返回行只占 leading 槽宽")
    lw2, tw2 = th.slot_widths_screen(MenuNode.submenu("s", []))
    check(lw2 == 0.0 and abs(tw2 - unit) < 1e-9, "子菜单只占 trailing 槽宽")
    lw3, tw3 = th.slot_widths_screen(MenuNode.action("x"))
    check(lw3 == 0.0 and tw3 == 0.0, "无图槽宽为 0")


def test_theme_names_registered():
    """主题引用的每个图元名都必须在 gfx.glyphs 注册（不新建 ui 私有图形）。"""
    th = ICON_THEME
    names = [th.back_leading, th.submenu_trailing, *th.class_leading.values()]
    for name in names:
        check(name in GLYPHS, f"图元 {name} 必须取自 gfx.glyphs 注册表")
    for name in OPEN_STROKE_GLYPHS:
        check(name in GLYPHS, f"开放图元分类 {name} 必须已注册")


def test_icons_module_zero_qt():
    here = os.path.dirname(__file__)
    src = open(os.path.join(here, "slime", "ui", "menu", "icons.py"), "r", encoding="utf-8").read()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                check(not a.name.startswith("PySide6"), "icons 零 Qt")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            check(not node.module.startswith("PySide6"), "icons 零 Qt")
            check(not node.module.startswith("slime"), "icons 包内相对导入")


def test_default_disabled_on_menu():
    from slime.ui.menu.view import SlimeMenu
    from slime.config import SlimeConfig

    menu = SlimeMenu(SlimeConfig())
    check(menu.icon_theme is None, "SlimeMenu 默认不启用图标主题")
    check(isinstance(ICON_THEME, IconTheme), "ICON_THEME 是现成可注入实例")


def _render(nodes, theme, icon_theme):
    """离屏画一张菜单图，返回 QImage（painter 原点平移到图像中心）。"""
    img = QImage(360, 280, QImage.Format.Format_ARGB32)
    img.fill(0)
    lat = RowLattice(0.0, 0.0, 80.0, 55.0, 20.0, 10.0, len(nodes))
    font = QFont()
    fm = QFontMetrics(font)
    p = QPainter(img)
    try:
        p.translate(180, 140)
        paint_menu_text(
            p,
            nodes=nodes,
            lattice=lat,
            S=2.0,
            font=font,
            fm=fm,
            cascade=menu_item_cascade(theme),
            open_amount=1.0,
            hover_index=-1,
            icon_theme=icon_theme,
        )
    finally:
        p.end()
    return img


def test_theme_switch_draws_glyphs():
    nodes = [MenuNode.back(), MenuNode.submenu("子菜单", []), MenuNode(MenuKind.ACTION, "演示", class_="demo")]
    img_plain = _render(nodes, UITheme(), None)
    img_icons = _render(nodes, UITheme(), ICON_THEME)
    b1 = bytes(img_plain.constBits())
    b2 = bytes(img_icons.constBits())
    check(b1 != b2, "注入 ICON_THEME 后必须多出图元像素（改主题即出图标）")
    # 非空像素必须严格变多（只增不删文字）
    n1 = sum(1 for i in range(0, len(b1), 4) if b1[i] or b1[i + 1] or b1[i + 2])
    n2 = sum(1 for i in range(0, len(b2), 4) if b2[i] or b2[i + 1] or b2[i + 2])
    check(n2 > n1, f"图标只增像素：无图 {n1} → 有图 {n2}")


def test_text_theme_hot_switch():
    """级联/字体逐帧从 UITheme 取：改主题（颜色/加粗）立即反映到像素。"""
    nodes = [MenuNode.action("设置"), MenuNode.action("退出")]
    img_a = _render(nodes, UITheme(), None)
    img_b = _render(nodes, UITheme(text_color_normal=(255, 0, 0)), None)
    check(bytes(img_a.constBits()) != bytes(img_b.constBits()), "热切换文字颜色立即生效")


def test_theme_dict_roundtrip():
    th = UITheme(font_bold=True, font_size_screen=18, text_color_hover=(1, 2, 3))
    d = th.to_dict()
    back = UITheme.from_dict(d)
    check(back == th, "UITheme→dict→UITheme 往返保真")
    check(d["font_size_screen"] == 18 and d["font_bold"] is True, "dict 保留被改字段")
    check(UITheme() != back, "改动确实生效（与默认不同）")


ALL_TESTS = [
    test_glyphs_for_semantics,
    test_slot_widths,
    test_theme_names_registered,
    test_icons_module_zero_qt,
    test_default_disabled_on_menu,
    test_theme_switch_draws_glyphs,
    test_text_theme_hot_switch,
    test_theme_dict_roundtrip,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"UI MENU ICONS TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL UI MENU ICONS TESTS PASSED")


if __name__ == "__main__":
    run_all()
