"""通用样式级联内核（C1，纯数据、零 Qt）。

目标：把「一个节点最终长什么样」从绘制代码里抽出来，变成可单测、可热切换的纯
数据计算。菜单先用，未来「史莱姆会话」复用同一内核。

选择器
------
* 节点类型 ``kind``（如 "panel" / "item"；schema 预留 ``class_`` 维度，本步不启用）；
* 伪状态 ``pseudo``：normal / hover / pressed / disabled。

三层来源（优先级从低到高）+ 继承
--------------------------------
1. **defaults**：内建兜底（按 kind）；
2. **parent**：父节点已解析样式（排版/颜色继承，子节点未声明即沿用）；
3. **theme**：UITheme 导出的规则，先叠该 kind 的 normal，再叠当前伪状态（状态只写差异）；
4. **inline**：节点内联覆盖，同样先 normal 后伪状态，优先级最高。

``compute_style`` / :meth:`Cascade.resolve` 返回扁平 ``{属性名: 值}`` 字典；值只允许
int/float/str/bool/tuple/None，**禁止 QColor/QPen 等 QtGui 对象**（AST 护栏强制），
绘制层（C5）才把这些纯数据翻译成 Qt 对象。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Mapping, Optional, Tuple

from .config import UITheme


class PseudoState(str, Enum):
    """节点伪状态（字符串枚举，便于做 dict 键与未来序列化）。"""

    NORMAL = "normal"
    HOVER = "hover"
    PRESSED = "pressed"
    DISABLED = "disabled"


# 属性值允许的纯数据类型（绘制对象一律不许进样式表）
StyleValue = Any
StyleMap = Dict[str, StyleValue]
# 规则键 = (节点类型, 伪状态值)
RuleKey = Tuple[str, str]


def _merge_into(base: StyleMap, overlay: Optional[Mapping[str, StyleValue]]) -> None:
    """把 overlay 浅并入 base（后者覆盖前者）；None 安全。"""
    if overlay:
        for key, value in overlay.items():
            base[key] = value


@dataclass
class Cascade:
    """一份可复用的级联表：内建兜底 + 主题规则；inline 在每次 resolve 时传入。

    构造后内部规则视为只读：resolve 不会改写它们，返回的是全新字典。
    """

    defaults: Dict[str, StyleMap] = field(default_factory=dict)
    theme: Dict[RuleKey, StyleMap] = field(default_factory=dict)

    def resolve(
        self,
        kind: str,
        pseudo: PseudoState = PseudoState.NORMAL,
        *,
        inline: Optional[Mapping[str, Mapping[str, StyleValue]]] = None,
        parent: Optional[StyleMap] = None,
    ) -> StyleMap:
        """按 defaults < parent < theme.normal < theme.<pseudo> < inline 顺序求最终样式。"""
        resolved: StyleMap = {}
        # 1) 内建兜底（深拷贝，避免外部改到默认表）
        _merge_into(resolved, deepcopy(self.defaults.get(kind, {})))
        # 2) 父节点继承
        if parent:
            _merge_into(resolved, parent)
        # 3) 主题：先 normal 基线，再当前伪状态差异（normal 不重复叠）
        _merge_into(resolved, self.theme.get((kind, PseudoState.NORMAL.value)))
        if pseudo is not PseudoState.NORMAL:
            _merge_into(resolved, self.theme.get((kind, pseudo.value)))
        # 4) 内联：同样 normal -> 伪状态
        if inline:
            _merge_into(resolved, inline.get(PseudoState.NORMAL.value))
            if pseudo is not PseudoState.NORMAL:
                _merge_into(resolved, inline.get(pseudo.value))
        return resolved


def compute_style(
    kind: str,
    pseudo: PseudoState = PseudoState.NORMAL,
    *,
    cascade: Cascade,
    inline: Optional[Mapping[str, Mapping[str, StyleValue]]] = None,
    parent: Optional[StyleMap] = None,
) -> StyleMap:
    """模块级函数式入口（等价 ``cascade.resolve``），供偏好无状态调用的地方使用。"""
    return cascade.resolve(kind, pseudo, inline=inline, parent=parent)


# ---- UITheme -> 菜单样式规则适配器（纯数据；把现状取色/描边/投影组织成规则）----

# 菜单项节点类型（面板行）
KIND_ITEM = "item"


def menu_item_cascade(theme: UITheme) -> Cascade:
    """把 UITheme 翻译成菜单项级联表，结果数值与历史 draw_text 逐项一致。

    - 排版/描边/投影等共享项只写在 normal；hover 仅覆盖文字颜色与 alpha，
      经级联自动继承其余属性，正对应历史「hovered 只换 text_color」。
    - 这里给的是**满额**样式（alpha 未乘开合度）；开合淡入仍由绘制层乘 open_amount。
    """
    normal: StyleMap = {
        # 排版
        "font_pixel_size": theme.font_size_screen,
        "font_bold": theme.font_bold,
        "font_family": theme.font_family,
        # 文字（normal 基线）
        "text_color": theme.text_color_normal,
        "text_alpha": theme.text_alpha_normal,
        # 描边
        "stroke_enabled": theme.text_stroke_enabled and theme.text_stroke_width_screen > 0,
        "stroke_color": theme.text_stroke_color,
        "stroke_width": theme.text_stroke_width_screen,
        "stroke_alpha": theme.text_stroke_alpha,
        # 投影
        "shadow_enabled": theme.text_shadow_enabled,
        "shadow_color": theme.text_shadow_color,
        "shadow_offset": theme.text_shadow_offset_screen,
        "shadow_alpha": theme.text_shadow_alpha,
    }
    hover: StyleMap = {
        "text_color": theme.text_color_hover,
        "text_alpha": theme.text_alpha_hover,
    }
    return Cascade(
        defaults={
            KIND_ITEM: {
                "text_color": (255, 255, 255),
                "text_alpha": 255,
                "stroke_enabled": False,
                "shadow_enabled": False,
            }
        },
        theme={
            (KIND_ITEM, PseudoState.NORMAL.value): normal,
            (KIND_ITEM, PseudoState.HOVER.value): hover,
        },
    )
