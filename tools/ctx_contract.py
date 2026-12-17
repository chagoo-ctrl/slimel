#!/usr/bin/env python3
"""ctx 属性契约自动生成器（阶段 3.2）。

主体各模块经 ``ctx.xxx`` 鸭子类型访问 SlimeBall。历史上「字段 → 写者 / 读者」
靠 DEV §6 手工维护，极易与代码脱节。本工具用 AST 静态扫描：

- slime_ball.py 内 ``self.xxx = ...``（含注解赋值）→ 字段初始化处 / 属主写入；
- slime/ 主体模块（排除 script）内 ``ctx.xxx``：
    * 出现在赋值目标（Assign / AnnAssign / AugAssign）→ 写者；
    * 其它出现 → 读者。

用法
----
    python tools/ctx_contract.py                 # 打印 Markdown 表到 stdout
    python tools/ctx_contract.py --write PATH    # 覆写自动契约文档（含 do-not-edit 头）
    python tools/ctx_contract.py --check         # 幽灵字段检查（未初始化/非方法/非 Qt 内建即失败）

纯静态、无需 GUI / Qt 环境（--check 的 Qt 内建白名单在无 Qt 时降级为空）。
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Dict, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "slime"
SLIME_BALL = ROOT / "slime_ball.py"

# 这些名字是方法（外部可 ctx.method(...) 调用），不算字段
_CTX_NAME = "ctx"
_SELF_NAME = "self"


def _body_module_files() -> list[Path]:
    """主体模块（slime/ 包下，排除整个 script 子包）。"""
    return [p for p in PKG.rglob("*.py")
            if "script" not in p.relative_to(PKG).parts]


def _module_label(path: Path) -> str:
    """文件 → 简短模块名（slime/states.py → states；slime/shapes/path.py → shapes.path）。"""
    rel = path.relative_to(ROOT).with_suffix("")
    parts = rel.parts
    assert parts[0] == "slime"
    return ".".join(parts[1:])


def _slime_ball_class() -> ast.ClassDef:
    tree = ast.parse(SLIME_BALL.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "SlimeBall":
            return node
    raise AssertionError("未找到 SlimeBall 类")


def _class_level_names(cls: ast.ClassDef) -> Set[str]:
    """类体内直接声明的名字（含类级 property 委托、类级赋值）。"""
    names: Set[str] = set()
    for node in cls.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    names.add(tgt.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
    return names


def _all_body_classes() -> dict[str, ast.ClassDef]:
    """主体内所有 类名 -> ClassDef（用于解析 SlimeBall 的 mixin 基类）。"""
    out: dict[str, ast.ClassDef] = {}
    for path in _body_module_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                out[node.name] = node
    return out


def collect_owner() -> Tuple[Set[str], Set[str]]:
    """返回 (slime_ball 初始化/写入的 self 字段, SlimeBall 方法名集合)。
    字段集合额外并入 SlimeBall 继承的主体内 mixin（如 LegacyFields）在类级
    声明的 property 兼容名。"""
    cls = _slime_ball_class()
    fields: Set[str] = set()
    methods: Set[str] = set()
    body_classes = _all_body_classes()
    # 传递并入基类的类级声明名（兼容 property）
    stack = [b.id for b in cls.bases if isinstance(b, ast.Name)]
    seen = set()
    while stack:
        bname = stack.pop()
        if bname in seen or bname not in body_classes:
            continue
        seen.add(bname)
        base_cls = body_classes[bname]
        fields |= _class_level_names(base_cls)
        stack += [b.id for b in base_cls.bases if isinstance(b, ast.Name)]
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            methods.add(node.name)
            for sub in ast.walk(node):
                if isinstance(sub, ast.Assign):
                    for tgt in sub.targets:
                        for a in ast.walk(tgt):
                            if (isinstance(a, ast.Attribute)
                                    and isinstance(a.value, ast.Name)
                                    and a.value.id == _SELF_NAME):
                                fields.add(a.attr)
                elif isinstance(sub, ast.AnnAssign):
                    if (isinstance(sub.target, ast.Attribute)
                            and isinstance(sub.target.value, ast.Name)
                            and sub.target.value.id == _SELF_NAME):
                        fields.add(sub.target.attr)
        # 类级 property 委托（如 FrameCache 兼容面）：Name 目标也算已声明字段
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    fields.add(tgt.id)
    return fields, methods


def _write_target_names(node: ast.AST) -> Set[str]:
    """收集一个赋值节点目标里的 ctx.<attr> 写集合。"""
    targets = []
    if isinstance(node, ast.Assign):
        targets = list(node.targets)
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        targets = [node.target]
    out: Set[str] = set()
    for tgt in targets:
        for a in ast.walk(tgt):
            if (isinstance(a, ast.Attribute)
                    and isinstance(a.value, ast.Name)
                    and a.value.id == _CTX_NAME):
                out.add(a.attr)
    return out


def collect_access() -> Dict[str, Dict[str, Set[str]]]:
    """返回 {field: {"writers": {module}, "readers": {module}}}。"""
    contract: Dict[str, Dict[str, Set[str]]] = {}

    def slot(field: str) -> Dict[str, Set[str]]:
        return contract.setdefault(field, {"writers": set(), "readers": set()})

    for path in _body_module_files():
        label = _module_label(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        written: Set[str] = set()
        # 先找所有写
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for f in _write_target_names(node):
                    written.add(f)
                    slot(f)["writers"].add(label)
        # 再找所有 ctx.attr 出现；不在写集合里的算读
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Name)
                    and node.value.id == _CTX_NAME):
                if node.attr not in written:
                    slot(node.attr)["readers"].add(label)
    return contract


def _qt_builtins() -> Set[str]:
    try:
        from PySide6.QtWidgets import QWidget
        from PySide6.QtCore import QObject
        return set(dir(QWidget)) | set(dir(QObject))
    except Exception:
        return set()


def find_ghosts() -> list[str]:
    """外部模块访问、但既未在 slime_ball 初始化、也不是方法/Qt 内建的字段。"""
    owner_fields, methods = collect_owner()
    contract = collect_access()
    qt = _qt_builtins()
    accessed = set(contract)
    return sorted(f for f in accessed
                  if f not in owner_fields and f not in methods and f not in qt)


def render_markdown() -> str:
    """生成「字段 → 写者 / 读者」Markdown 表（按字段名排序）。"""
    contract = collect_access()
    lines = [
        "<!-- AUTO-GENERATED by tools/ctx_contract.py，请勿手工编辑；",
        "     运行 `python tools/ctx_contract.py --write docs/ctx_contract.md` 重新生成。 -->",
        "# ctx 属性契约（自动产出）",
        "",
        "主体模块经 `ctx.xxx` 对 SlimeBall 的访问关系，由 AST 静态扫描得到",
        "（写=出现在赋值目标；读=其它出现；slime_ball 属主自身的写单列）。",
        "",
        "| 字段 | 外部写者 | 外部读者 |",
        "|------|----------|----------|",
    ]
    _, methods = collect_owner()
    for field in sorted(contract):
        if field in methods:
            continue  # 方法不是字段
        w = ", ".join(sorted(contract[field]["writers"])) or "—"
        r = ", ".join(sorted(contract[field]["readers"])) or "—"
        lines.append(f"| `{field}` | {w} | {r} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ctx 属性契约生成/校验")
    parser.add_argument("--write", metavar="PATH", help="把 Markdown 契约写入指定文件")
    parser.add_argument("--check", action="store_true", help="幽灵字段检查，有则非零退出")
    args = parser.parse_args(argv)

    if args.check:
        ghosts = find_ghosts()
        if ghosts:
            print("外部模块访问了未初始化的 ctx 幽灵字段：" + ", ".join(ghosts),
                  file=sys.stderr)
            return 1
        print(f"ctx 契约检查通过（{len(collect_access())} 个被访问名字）。")
        return 0

    md = render_markdown()
    if args.write:
        out = Path(args.write)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"已写入 {out}（{md.count(chr(10))} 行）。")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
