"""菜单结构模型（C2，零 Qt、零绘制）。

把历史上散在 SlimeMenu 里的三件事收进纯数据模型：
* 裸元组 ``(label, callback)`` 与魔法字符串 ``'submenu'/'back'`` 收编为
  :class:`MenuKind` 枚举 + :class:`MenuNode` 节点（预留 class 与 leading/trailing 三段槽）；
* 根节点树 + 子菜单页面栈 + hover/busy 状态由 :class:`MenuModel` 统一持有；
* 页面导航（进入子菜单/返回/程序化跳转/原地换页/按标题路径重建）全在这里，
  SlimeMenu 只做动画与绘制，方法一行委托、对外签名冻结。

为不破坏仍在使用 ``(label, payload)`` 元组的接线（slime_ball/menu_builder），
:meth:`MenuNode.from_legacy` 负责把旧元组转换成节点；模型对外方法继续接受旧元组列表。
Layer0：只依赖标准库，不 import Qt、不 import 任何 slime 模块。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, List, Optional, Tuple, Union

# 返回项的统一文案（历史字面量 "← 返回" 收编为命名常量）
BACK_LABEL = "← 返回"

# 旧接线仍在使用的 (label, payload) 元组
LegacyItem = Tuple[str, Any]
# 叶子回调：返回 True 表示「保持菜单打开」
LeafCallback = Callable[[], Any]


class MenuKind(Enum):
    """菜单项种类（取代魔法字符串 'submenu'/'back'）。"""

    ACTION = auto()     # 叶子动作（callback 为 None 表示禁用项，点击无反应）
    SUBMENU = auto()    # 子菜单入口（children 为下一层节点）
    BACK = auto()       # 返回上一页


@dataclass
class MenuNode:
    """一个菜单项节点。leading/trailing/class_ 为 C3 三段槽与样式 class 预留，本步不启用。"""

    kind: MenuKind
    label: str
    # ACTION 的叶子回调（None=禁用项）
    callback: Optional[LeafCallback] = None
    # SUBMENU 的子节点
    children: Optional[List["MenuNode"]] = field(default=None)
    # 样式 class（C1 选择器 schema 预留）
    class_: Optional[str] = None
    # 三段槽：前导/尾随图元（C3 box、C8 图标主题才填充）
    leading: object = None
    trailing: object = None

    @classmethod
    def action(cls, label: str, callback: Optional[LeafCallback] = None) -> "MenuNode":
        return cls(MenuKind.ACTION, label, callback=callback)

    @classmethod
    def submenu(cls, label: str, children: List["MenuNode"]) -> "MenuNode":
        return cls(MenuKind.SUBMENU, label, children=list(children))

    @classmethod
    def back(cls, label: str = BACK_LABEL) -> "MenuNode":
        return cls(MenuKind.BACK, label)

    @staticmethod
    def from_legacy(label: str, payload: Any) -> "MenuNode":
        """把旧 ``(label, payload)`` 元组转成节点（递归转换子菜单）。

        payload 取值：可调用对象/None=叶子动作；``('submenu', items)``=子菜单；
        ``('back',)``=返回项。
        """
        if isinstance(payload, tuple) and payload:
            tag = payload[0]
            if tag == "submenu":
                children = [MenuNode.from_legacy(child_label, child_payload)
                            for child_label, child_payload in payload[1]]
                return MenuNode.submenu(label, children)
            if tag == "back":
                return MenuNode.back(label)
        # 叶子：可调用则保留，其余（None 等）按禁用项处理
        return MenuNode.action(label, payload if callable(payload) else None)


# 一页 = (页面标题, 该页节点列表)
Page = Tuple[str, List[MenuNode]]


class MenuModel:
    """菜单节点树 + 页面栈 + hover/busy 状态（纯逻辑，无 Qt、无绘制）。"""

    def __init__(self) -> None:
        self.root: List[MenuNode] = []
        self.stack: List[Page] = []
        self.hover_index: int = -1       # -1=无悬停（历史哨兵）
        self.busy: bool = False          # 忙碌只读：禁悬停、吞点击

    # ---------- 根条目构建（接受旧元组，签名冻结）----------
    def add_item(self, label: str, callback: Optional[LeafCallback]) -> None:
        self.root.append(MenuNode.action(label, callback))

    def add_submenu(self, label: str, sub_items: List[LegacyItem]) -> None:
        children = [MenuNode.from_legacy(child_label, child_payload)
                    for child_label, child_payload in sub_items]
        self.root.append(MenuNode.submenu(label, children))

    def clear(self) -> None:
        self.root.clear()
        self.stack.clear()
        self.busy = False
        self.hover_index = -1

    def replace_root(self, root_items: List[LegacyItem]) -> None:
        """重建根，同时尽量按标题路径恢复当前子菜单页（动态刷新 ✓/○ 标记用）。"""
        path = [title for title, _ in self.stack]
        self.root = [MenuNode.from_legacy(label, payload) for label, payload in root_items]
        if not path:
            return
        new_stack: List[Page] = []
        current_level = self.root
        for title in path:
            match = next(
                (node for node in current_level
                 if node.kind is MenuKind.SUBMENU and node.label == title), None)
            if match is None:
                break
            page = list(match.children or []) + [MenuNode.back()]
            new_stack.append((title, page))
            current_level = page
        self.stack = new_stack

    # ---------- 页面导航 ----------
    def _build_page(self, title: str, items: List[LegacyItem], add_back: bool) -> Page:
        nodes = [MenuNode.from_legacy(label, payload) for label, payload in items]
        if add_back:
            nodes.append(MenuNode.back())
        return title, nodes

    def goto_page(self, title: str, items: List[LegacyItem], add_back: bool = True) -> None:
        """程序化进入子页面（等价点击子菜单，由代码驱动）。"""
        self.stack.append(self._build_page(title, items, add_back))
        self.hover_index = -1

    def replace_page(self, title: str, items: List[LegacyItem], add_back: bool = True) -> None:
        """原地替换当前页（确认→安装中→结果，不增加栈深）。"""
        page = self._build_page(title, items, add_back)
        if self.stack:
            self.stack[-1] = page
        else:
            self.stack.append(page)
        self.hover_index = -1

    def pop_page(self) -> None:
        """程序化返回上一页（等价点返回项）。"""
        if self.stack:
            self.stack.pop()
        self.hover_index = -1

    def enter_submenu(self, node: MenuNode) -> None:
        """点击 SUBMENU 节点：压入其子节点页并追加返回项。"""
        page = list(node.children or []) + [MenuNode.back()]
        self.stack.append((node.label, page))
        self.hover_index = -1

    def go_back(self) -> None:
        """点击 BACK 节点：弹出当前页。"""
        if self.stack:
            self.stack.pop()
        self.hover_index = -1

    def set_busy(self, flag: bool) -> None:
        """忙碌只读模式：开启后禁悬停。"""
        self.busy = bool(flag)
        if flag:
            self.hover_index = -1

    # ---------- 读取 ----------
    def visible_nodes(self) -> List[MenuNode]:
        """当前页面应显示的节点（子页面栈顶，否则根页面）。"""
        if self.stack:
            return self.stack[-1][1]
        return self.root
