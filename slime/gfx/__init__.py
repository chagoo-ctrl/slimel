"""gfx —— 通用绘制地基（Layer0，最底层，只依赖 Qt 的 QtCore/QtGui）。

三层绘制体系（绘制与界面体系化计划）的最底一层，向 shapes / eye / lens /
particles / render / ui 等所有上层提供**无状态、零 ctx、可复用**的路径原语、
平滑、文字路径、笔刷工厂、绘制三件套与具名图元。

分层铁律（DEV §3）：
- gfx 只许 import PySide6 的 QtCore/QtGui（QPainterPath/QColor/QPen/QFont…），
  禁止 QtWidgets、禁止 import 任何 slime 业务模块（反向依赖由架构护栏看守）；
- gfx 不做动画时钟、不持有可变状态、不读 config/ctx；一切输入显式传参。

子模块：
    primitives.py  零 ctx 路径原语（circle/rect/rounded_rect/squircle/polygon/triangle）
    smooth.py      点列 → 二次贝塞尔平滑闭合路径（自 physics 迁入）
    text_path.py   文字 → 居中/对齐路径（合并 menu/form 两份）
    pen.py         with_alpha / rounded_pen 颜色笔刷工厂
    paint_kit.py   投影 → 描边 → 填充 三件套
    glyphs.py      具名语义图元 + 注册表（disc/ring/check/chevron/arrow/slime…）
"""

from .glyphs import (
    GLYPHS,
    build_glyph,
    glyph_arrow_left,
    glyph_check,
    glyph_chevron_right,
    glyph_disc,
    glyph_ring,
    glyph_slime,
    glyph_squircle,
    glyph_toggle_dot,
)
from .paint_kit import paint_text_triplet
from .pen import rounded_pen, with_alpha
from .primitives import (
    polygon_path,
    prim_circle_path,
    prim_rect_path,
    regular_polygon_path,
    rounded_rect_path,
    squircle_path,
    triangle_path,
)
from .smooth import smooth_path
from .text_path import aligned_text_path, centered_text_path

__all__ = [
    # 路径原语
    "prim_circle_path",
    "prim_rect_path",
    "rounded_rect_path",
    "regular_polygon_path",
    "triangle_path",
    "squircle_path",
    "polygon_path",
    # 平滑
    "smooth_path",
    # 文字路径
    "aligned_text_path",
    "centered_text_path",
    # 笔刷工厂
    "with_alpha",
    "rounded_pen",
    # 绘制三件套
    "paint_text_triplet",
    # 图元
    "GLYPHS",
    "build_glyph",
    "glyph_disc",
    "glyph_ring",
    "glyph_squircle",
    "glyph_check",
    "glyph_chevron_right",
    "glyph_arrow_left",
    "glyph_toggle_dot",
    "glyph_slime",
]
