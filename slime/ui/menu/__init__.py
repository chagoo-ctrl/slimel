"""菜单黑盒子包（阶段 C）：端口、模型、布局、控制器、绘制逐步落地。

C0 三端口 / C2 model / C3 box / C4 controller / C5 menu_paint / C6 view /
C8 icons（可选图标主题，默认不启用）已落地；旧 ``from slime.menu import SlimeMenu``
兼容路径统一并入 ``slime.legacy`` 门面，内部代码直接从 ``slime.ui.menu.view`` 导入。
"""

from .controller import (
    ACTIVE_EPSILON,
    DRAW_MIN_OPEN,
    HOVER_NONE,
    OPEN_CLOSED,
    OPEN_FULL,
    SIZE_SNAP_EPSILON,
    MenuController,
    MenuGeometry,
)
from .icons import (
    DEFAULT_CLASS_LEADING,
    ICON_THEME,
    OPEN_STROKE_GLYPHS,
    IconTheme,
)
from .menu_paint import (
    paint_menu_text,
    resolve_menu_styles,
    row_pseudo,
    shared_effects,
)
from .model import (
    BACK_LABEL,
    MenuKind,
    MenuModel,
    MenuNode,
)
from .ports import (
    FontMetricsMeasurer,
    MenuInput,
    MenuIntent,
    MenuIntentKind,
    TextMeasurer,
)

# C6：Qt 薄视图最后导出（依赖上面的 model/controller/menu_paint）
from .view import SlimeMenu

__all__ = [
    "FontMetricsMeasurer",
    "MenuInput",
    "MenuIntent",
    "MenuIntentKind",
    "TextMeasurer",
    "BACK_LABEL",
    "MenuKind",
    "MenuModel",
    "MenuNode",
    "ACTIVE_EPSILON",
    "DRAW_MIN_OPEN",
    "HOVER_NONE",
    "OPEN_CLOSED",
    "OPEN_FULL",
    "SIZE_SNAP_EPSILON",
    "MenuController",
    "MenuGeometry",
    "DEFAULT_CLASS_LEADING",
    "ICON_THEME",
    "OPEN_STROKE_GLYPHS",
    "IconTheme",
    "paint_menu_text",
    "resolve_menu_styles",
    "row_pseudo",
    "shared_effects",
    "SlimeMenu",
]
