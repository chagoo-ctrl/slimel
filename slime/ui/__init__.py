"""slime.ui —— 通用界面内核（黑盒模块）。
本包只依赖 PySide6 的 QtCore/QtGui 与更底层的 slime.gfx，不依赖任何业务模块。
当前落地：菜单（含球内表单共用的外观/布局切片）。
配置切片见 :mod:`slime.ui.config`：去数字编号，字段名即身份，
每个设置字段下一行用注释说明「改它会改变什么」。
样式级联内核见 :mod:`slime.ui.style`：纯数据、零 Qt，伪状态 + 三层来源 + 继承。
三段槽盒模型见 :mod:`slime.ui.box`：纯数据、零 Qt，面板/行/文字槽/命中几何。
"""

from .box import Rect, Row, RowLattice, panel_half_size
from .config import UIConfig, UILayout, UITheme
from .style import (
    Cascade,
    PseudoState,
    compute_style,
    menu_item_cascade,
)

__all__ = [
    "UIConfig",
    "UILayout",
    "UITheme",
    "Cascade",
    "PseudoState",
    "compute_style",
    "menu_item_cascade",
    "Rect",
    "Row",
    "RowLattice",
    "panel_half_size",
]
