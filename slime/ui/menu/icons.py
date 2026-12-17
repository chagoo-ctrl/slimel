"""菜单图元主题（C8/C-3：零 Qt、零业务依赖的纯数据）。

本模块**只声明语义节点 → 具名图元**的映射，不写任何私有图形代码：图元几何
一律取 ``slime.gfx.glyphs`` 的注册表（build_glyph 按名取路径），做到「换主题即
换外观」。:data:`ICON_THEME` 是一份**可选且默认不启用**的主题：

* BACK 返回行    leading  = ``arrow_left``；
* SUBMENU 子菜单 trailing = ``chevron_right``；
* ``class_='demo'`` 的演示项 leading = ``slime``（迷你史莱姆剪影）；
* 其余 ACTION 叶子无图标（默认菜单不带任何图标，外观零变更）。

启用方式是把主题实例注入 ``SlimeMenu.icon_theme``（默认 None=不启用），不进
SETTINGS、不改 UITheme 字段数；本模块只产出图元**名字**与槽宽，真正画路径在
menu_paint（它知道 QPainter/S）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

from .model import MenuKind, MenuNode

#: 开放折线类图元（绘制时 stroke）；注册表其余图元为闭合路径（fill）
OPEN_STROKE_GLYPHS = frozenset({"check", "chevron_right", "arrow_left"})

#: 样式 class_ → leading 图元名的默认映射（演示项前的迷你史莱姆）
DEFAULT_CLASS_LEADING: Mapping[str, str] = MappingProxyType({"demo": "slime"})


@dataclass(frozen=True)
class IconTheme:
    """一份菜单图标主题（不可变纯数据）。

    所有 ``*_leading``/``*_trailing`` 字段都是 gfx.glyphs 注册表中的图元名，
    置 None 表示该语义不带图元；尺寸/间距以**屏幕像素**给出（与 label_slot 的
    leading_w_screen/trailing_w_screen 口径一致）。
    """

    # BACK 返回行的前导图元（None=返回行也不带图）
    back_leading: Optional[str] = "arrow_left"
    # SUBMENU 子菜单行的尾随图元
    submenu_trailing: Optional[str] = "chevron_right"
    # 按节点 class_ 取前导图元（优先级高于 back_leading）
    class_leading: Mapping[str, str] = field(
        default_factory=lambda: DEFAULT_CLASS_LEADING)
    # 图元正方形边长（屏幕像素）
    glyph_size_screen: float = 12.0
    # 图元与文字之间的内间距（屏幕像素）
    glyph_gap_screen: float = 6.0

    def glyphs_for(self, node: MenuNode) -> Tuple[Optional[str], Optional[str]]:
        """返回节点的 (leading 图元名, trailing 图元名)，无则对应位置为 None。"""
        leading: Optional[str] = None
        if node.class_ is not None:
            leading = self.class_leading.get(node.class_)
        if node.kind is MenuKind.BACK and leading is None:
            leading = self.back_leading
        trailing = (self.submenu_trailing
                    if node.kind is MenuKind.SUBMENU else None)
        return leading, trailing

    def slot_widths_screen(self, node: MenuNode) -> Tuple[float, float]:
        """该行 leading/trailing 应占据的屏幕宽度（图元宽 + 内间距），无图为 0。"""
        lead_name, trail_name = self.glyphs_for(node)
        unit = self.glyph_size_screen + self.glyph_gap_screen
        return (unit if lead_name else 0.0,
                unit if trail_name else 0.0)


#: 可选图标主题实例（默认不启用：SlimeMenu.icon_theme 初始为 None）
ICON_THEME: Optional[IconTheme] = IconTheme()
