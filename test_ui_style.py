#!/usr/bin/env python3
"""ui.style 样式级联内核单测（C1，纯 Python，不依赖 Qt）。

覆盖：三层来源优先级、伪状态回退、父节点继承、内联最高优先、结果独立不污染源规则、
menu_item_cascade 逐项复现 UITheme 现状取值、style.py 零 QtGui 依赖。
运行：python test_ui_style.py
"""
import ast
import os

from slime.ui.config import UITheme
from slime.ui.style import (
    Cascade,
    KIND_ITEM,
    PseudoState,
    compute_style,
    menu_item_cascade,
)

errors = []
def check(cond, msg):
    if not cond:
        errors.append(msg)


def test_layer_precedence():
    # 每个键只在「预期获胜层及以下」出现，逐层验证 defaults < parent <
    # theme.normal < theme.pseudo < inline。
    cascade = Cascade(
        defaults={"n": {"d": "default", "p": "default", "t": "default",
                        "tp": "default", "i": "default"}},
        theme={
            ("n", "normal"): {"t": "theme", "tp": "theme", "i": "theme"},
            ("n", "hover"): {"tp": "hover"},
        },
    )
    parent = {"p": "parent", "t": "parent", "tp": "parent", "i": "parent"}
    inline = {"normal": {"i": "inline-normal"}}
    normal = cascade.resolve("n", PseudoState.NORMAL, inline=inline, parent=parent)
    hover = cascade.resolve("n", PseudoState.HOVER, inline=inline, parent=parent)
    check(normal["d"] == "default", "无人覆盖时保留 defaults")
    check(normal["p"] == "parent", "parent 覆盖 defaults")
    check(normal["t"] == "theme", "theme.normal 覆盖 parent")
    check(normal["i"] == "inline-normal", "inline.normal 最高优先")
    check(hover["p"] == "parent", "hover 未触及的键沿用 parent")
    check(hover["t"] == "theme", "hover 继承 theme.normal")
    check(hover["tp"] == "hover", "theme.hover 覆盖 theme.normal")
    check(hover["i"] == "inline-normal", "hover 无内联时沿用 inline.normal")


def test_pseudo_fallback_to_normal():
    # pressed 没有任何规则时，完整回退到 normal
    cascade = Cascade(theme={("n", "normal"): {"x": 1, "y": 2}})
    pressed = cascade.resolve("n", PseudoState.PRESSED)
    check(pressed == {"x": 1, "y": 2}, "无伪状态规则时回退 normal")


def test_inheritance_and_independence():
    cascade = Cascade(theme={("child", "normal"): {"own": 1}})
    parent_style = {"font": "inherit-me", "own": 999}
    out = cascade.resolve("child", parent=parent_style)
    check(out["font"] == "inherit-me", "继承父节点样式")
    check(out["own"] == 1, "自身规则覆盖继承值")
    # 结果是全新字典：改结果不影响规则表，二次解析一致
    out["own"] = 12345
    again = cascade.resolve("child", parent=parent_style)
    check(again["own"] == 1, "resolve 结果独立，不污染源规则")


def test_functional_entry_equivalent():
    cascade = Cascade(theme={("n", "normal"): {"k": "v"}})
    a = cascade.resolve("n")
    b = compute_style("n", cascade=cascade)
    check(a == b, "compute_style 等价于 cascade.resolve")


def test_menu_item_cascade_matches_theme():
    theme = UITheme()
    cascade = menu_item_cascade(theme)
    normal = cascade.resolve(KIND_ITEM, PseudoState.NORMAL)
    hover = cascade.resolve(KIND_ITEM, PseudoState.HOVER)
    # normal 逐项等于 UITheme 现状
    check(normal["text_color"] == tuple(theme.text_color_normal), "normal 文字色")
    check(normal["text_alpha"] == theme.text_alpha_normal, "normal alpha")
    check(normal["font_pixel_size"] == theme.font_size_screen, "字号")
    check(normal["font_bold"] == theme.font_bold, "加粗")
    check(normal["stroke_color"] == tuple(theme.text_stroke_color), "描边色")
    check(normal["stroke_width"] == theme.text_stroke_width_screen, "描边宽")
    check(normal["shadow_offset"] == theme.text_shadow_offset_screen, "投影偏移")
    # 默认描边开且宽 1.5>0 -> enabled
    check(normal["stroke_enabled"] == (theme.text_stroke_enabled
                                      and theme.text_stroke_width_screen > 0),
          "stroke_enabled 与历史 (enabled and width>0) 一致")
    # hover 只换文字颜色/alpha，其余从 normal 继承
    check(hover["text_color"] == tuple(theme.text_color_hover), "hover 文字色")
    check(hover["text_alpha"] == theme.text_alpha_hover, "hover alpha")
    check(hover["stroke_width"] == theme.text_stroke_width_screen, "hover 继承描边宽")
    check(hover["font_pixel_size"] == theme.font_size_screen, "hover 继承字号")
    # 描边宽度为 0 时 stroke_enabled 必为 False（历史绘制门）
    no_stroke = menu_item_cascade(UITheme(text_stroke_enabled=True, text_stroke_width_screen=0.0))
    check(no_stroke.resolve(KIND_ITEM)["stroke_enabled"] is False, "宽 0 时描边门关闭")


def test_style_is_pure_python():
    src_path = os.path.join(os.path.dirname(__file__), "slime", "ui", "style.py")
    tree = ast.parse(open(src_path, "r", encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                check(not a.name.startswith("PySide6"), "style 不得 import PySide6")
        elif isinstance(node, ast.ImportFrom) and node.module:
            check(not node.module.startswith("PySide6"), "style 不得 from PySide6")


ALL_TESTS = [
    test_layer_precedence,
    test_pseudo_fallback_to_normal,
    test_inheritance_and_independence,
    test_functional_entry_equivalent,
    test_menu_item_cascade_matches_theme,
    test_style_is_pure_python,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"UI STYLE TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL UI STYLE TESTS PASSED")


if __name__ == "__main__":
    run_all()
