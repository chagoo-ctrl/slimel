#!/usr/bin/env python3
"""ui.menu.model 结构模型单测（C2，纯 Python，不依赖 Qt）。

覆盖：旧元组→节点转换、根/子菜单/返回导航、程序化跳转/换页/返回、
replace_root 按标题路径恢复、busy/hover 状态、模型零 Qt 依赖。
运行：python test_ui_menu_model.py
"""
import ast
import os

from slime.ui.menu.model import (
    BACK_LABEL,
    MenuKind,
    MenuModel,
    MenuNode,
)

errors = []
def check(cond, msg):
    if not cond:
        errors.append(msg)


def _noop():
    return None


def test_from_legacy():
    action = MenuNode.from_legacy("开", _noop)
    check(action.kind is MenuKind.ACTION and action.callback is _noop, "可调用→ACTION")
    disabled = MenuNode.from_legacy("禁", None)
    check(disabled.kind is MenuKind.ACTION and disabled.callback is None, "None→禁用 ACTION")
    back = MenuNode.from_legacy("返回", ("back",))
    check(back.kind is MenuKind.BACK and back.label == "返回", "('back',)→BACK")
    sub = MenuNode.from_legacy("更多", ("submenu", [("x", _noop), ("r", ("back",))]))
    check(sub.kind is MenuKind.SUBMENU, "('submenu',...)→SUBMENU")
    check(len(sub.children) == 2, "子菜单递归转换")
    check(sub.children[0].kind is MenuKind.ACTION and sub.children[1].kind is MenuKind.BACK,
          "子节点类型正确")


def test_build_and_enter_back():
    model = MenuModel()
    model.add_item("设置", _noop)
    model.add_submenu("脚本", [("a", _noop), ("b", None)])
    root = model.visible_nodes()
    check(len(root) == 2 and root[0].kind is MenuKind.ACTION and root[1].kind is MenuKind.SUBMENU,
          "根节点构建")
    model.enter_submenu(root[1])
    page = model.visible_nodes()
    # 子两项 + 自动追加的返回项
    check([n.label for n in page] == ["a", "b", BACK_LABEL], "进入子菜单追加返回项")
    check(page[-1].kind is MenuKind.BACK, "末项为 BACK")
    check(model.hover_index == -1, "进入子菜单重置 hover")
    model.go_back()
    check(model.visible_nodes() is root, "返回后回到根")


def test_programmatic_navigation():
    model = MenuModel()
    model.goto_page("P1", [("x", _noop)], add_back=True)
    check([n.label for n in model.visible_nodes()] == ["x", BACK_LABEL], "goto 追加返回")
    model.goto_page("P2", [("y", _noop)], add_back=False)
    check([n.label for n in model.visible_nodes()] == ["y"], "goto add_back=False 不追加")
    # replace_page 不增栈深
    depth = len(model.stack)
    model.replace_page("P2b", [("z", _noop)], add_back=False)
    check(len(model.stack) == depth and model.visible_nodes()[0].label == "z", "replace 不增栈深")
    # 空栈时 replace 退化为压入
    empty = MenuModel()
    empty.replace_page("Q", [("q", _noop)], add_back=False)
    check(len(empty.stack) == 1 and empty.visible_nodes()[0].label == "q", "空栈 replace 压入")
    model.pop_page()
    model.pop_page()
    check(len(model.stack) == 0, "pop 到空")


def test_replace_root_preserves_path():
    model = MenuModel()
    model.add_item("顶层", _noop)
    model.add_submenu("脚本", [("s1", _noop)])
    model.enter_submenu(model.root[1])
    check(model.visible_nodes()[0].label == "s1", "先进入脚本页")
    # 重建根（回调换新对象），标题路径仍在 → 自动重新展开到脚本页
    model.replace_root([("顶层", _noop), ("脚本", ("submenu", [("s2", _noop)]))])
    page = model.visible_nodes()
    check(page[0].label == "s2" and page[-1].kind is MenuKind.BACK, "按标题路径恢复子页")
    # 路径上的子菜单消失 → 停在最近层级（此处回根）
    model.replace_root([("顶层", _noop)])
    check(len(model.visible_nodes()) == 1 and model.visible_nodes()[0].label == "顶层",
          "路径缺失时回退到最近层级")


def test_busy_and_hover():
    model = MenuModel()
    model.hover_index = 2
    model.set_busy(True)
    check(model.busy is True and model.hover_index == -1, "busy 清零 hover")
    model.set_busy(False)
    check(model.busy is False, "解除 busy")
    model.add_item("a", _noop)
    model.hover_index = 1
    model.clear()
    check(not model.root and not model.stack and model.busy is False, "clear 全清")


def test_model_is_qt_free():
    src_path = os.path.join(os.path.dirname(__file__), "slime", "ui", "menu", "model.py")
    tree = ast.parse(open(src_path, "r", encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                check(not a.name.startswith("PySide6"), "model 不得 import PySide6")
                check(not a.name.startswith("slime"), "model 不得 import slime.*")
        elif isinstance(node, ast.ImportFrom) and node.module:
            check(not node.module.startswith("PySide6"), "model 不得 from PySide6")
            check(not node.module.startswith("slime"), "model 不得 from slime.*")


ALL_TESTS = [
    test_from_legacy,
    test_build_and_enter_back,
    test_programmatic_navigation,
    test_replace_root_preserves_path,
    test_busy_and_hover,
    test_model_is_qt_free,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"UI MENU MODEL TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL UI MENU MODEL TESTS PASSED")


if __name__ == "__main__":
    run_all()
