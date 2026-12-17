"""菜单文字绘制（C5/M3.1：真正消费 C1 样式内核的绘制层）。

C1 的 :func:`slime.ui.style.menu_item_cascade` 只产出**纯数据**样式表，C2 定结构、
C3 定几何、C4 定状态机；本模块是最后一块：把「每行的伪状态样式 + 盒模型行槽 +
开合淡入」翻译成 Qt 绘制调用，顺序固定为 **共享效果（投影/描边）→ 逐行文字路径 →
投影→描边→填充**（gfx.paint_kit 三件套）。

边界约定：
* 纯数据规划（:func:`row_pseudo`/:func:`resolve_menu_styles`）不碰 Qt，可脱离
  QApplication 单测；Qt 对象只在 :func:`paint_menu_text` 内出现。
* 几何（RowLattice）、字体（QFont/QFontMetrics，惰性签名缓存）由薄视图 SlimeMenu
  在边界准备好后传入；本模块不持有 ctx、不读 cfg、不做动画。
* 样式表给的是**满额** alpha，开合淡入（×open_amount）只在本层乘，保证与历史
  draw_text 逐像素一致；默认无图标，leading/trailing 槽宽为 0（C8 才传入图元宽）。

Layer0：只依赖 PySide6.QtCore/QtGui、更底层的 slime.gfx 与同包零 Qt 内核，
禁止 QtWidgets、不依赖任何业务模块。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from PySide6.QtCore import QRectF
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPen

from ...gfx.glyphs import build_glyph
from ...gfx.paint_kit import paint_text_triplet
from ...gfx.pen import rounded_pen, with_alpha
from ...gfx.text_path import centered_text_path
from ..box import RowLattice
from ..style import KIND_ITEM, PseudoState, compute_style
from .controller import DRAW_MIN_OPEN
from .icons import OPEN_STROKE_GLYPHS
from .model import MenuNode

if TYPE_CHECKING:
    from ..style import Cascade, StyleMap
    from .icons import IconTheme

# 共享效果包：(描边笔 or None, 投影色 or None, 投影偏移)
SharedEffects = Tuple[Optional[QPen], Optional[object], Tuple[float, float]]


def row_pseudo(index: int, hover_index: int) -> PseudoState:
    """第 index 行的伪状态：等于悬停行才是 HOVER，其余 NORMAL（busy 由上层清 hover）。"""
    return PseudoState.HOVER if index == hover_index else PseudoState.NORMAL


def resolve_menu_styles(
    cascade: "Cascade",
    row_count: int,
    hover_index: int,
) -> List["StyleMap"]:
    """纯数据：为每一行求一份独立的满额样式表（结果互不共享、不污染级联表）。"""
    styles: List[Dict[str, object]] = []
    for i in range(row_count):
        styles.append(compute_style(
            KIND_ITEM, row_pseudo(i, hover_index), cascade=cascade))
    return styles


def shared_effects(normal: "StyleMap", open_amount: float) -> SharedEffects:
    """从 normal 样式构建所有行共用的描边笔/投影（hover 只改文字色，故共享安全）。"""
    stroke_pen = None
    if normal["stroke_enabled"]:
        stroke_pen = rounded_pen(
            normal["stroke_color"], normal["stroke_width"],
            int(normal["stroke_alpha"] * open_amount))
    shadow_color = None
    shadow_offset: Tuple[float, float] = (0.0, 0.0)
    if normal["shadow_enabled"]:
        shadow_color = with_alpha(
            normal["shadow_color"], int(normal["shadow_alpha"] * open_amount))
        off = float(normal["shadow_offset"])
        shadow_offset = (off, off)
    return stroke_pen, shadow_color, shadow_offset


def _paint_glyph(painter: QPainter, name: Optional[str],
                 x: float, y: float, size: float, color) -> None:
    """在屏幕坐标矩形 (x,y,size,size) 内画一个具名图元（C8）。

    开放折线图元（arrow/chevron/check）用与文字同色的圆角笔 stroke；闭合图元
    （slime/disc/...）直接 fill。图元几何全部来自 gfx.glyphs，本处不造私有图形。
    """
    if name is None or size <= 0:
        return
    path = build_glyph(name, QRectF(x, y, size, size))
    if name in OPEN_STROKE_GLYPHS:
        painter.strokePath(path, rounded_pen(color, max(1.0, size * 0.14)))
    else:
        painter.fillPath(path, color)


def paint_menu_text(
    painter: QPainter,
    *,
    nodes: List[MenuNode],
    lattice: RowLattice,
    S: float,
    font: QFont,
    fm: QFontMetrics,
    cascade: "Cascade",
    open_amount: float,
    hover_index: int,
    draw_min_open: float = DRAW_MIN_OPEN,
    icon_widths: Optional[List[Tuple[float, float]]] = None,
    icon_theme: "Optional[IconTheme]" = None,
) -> None:
    """按盒模型行槽与级联样式画全部菜单文字（屏幕分辨率，调用方已 begin painter）。

    icon_theme：C8 可选图标主题（默认 None=不带图标，文字槽=整行、水平居中，与
    历史逐字一致）；注入后按节点语义取 gfx.glyphs 具名图元画在 leading/trailing。
    icon_widths：每行显式 ``(leading_w_screen, trailing_w_screen)`` 覆盖（一般由
    icon_theme 自动推导，仅测试/特殊布局使用）。
    """
    if open_amount <= draw_min_open:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    # 共享描边/投影取 normal 基线（hover 只覆盖文字颜色与 alpha）
    normal = compute_style(KIND_ITEM, PseudoState.NORMAL, cascade=cascade)
    stroke_pen, shadow_color, shadow_offset = shared_effects(normal, open_amount)
    styles = resolve_menu_styles(cascade, len(nodes), hover_index)
    for i, node in enumerate(nodes):
        # C8：主题决定图元名与槽宽（无主题则全 0，等价历史无图标居中）
        lead_name, trail_name = (None, None)
        lead_w, trail_w = 0.0, 0.0
        if icon_theme is not None:
            lead_name, trail_name = icon_theme.glyphs_for(node)
            lead_w, trail_w = icon_theme.slot_widths_screen(node)
        if icon_widths is not None and i < len(icon_widths):
            lead_w, trail_w = icon_widths[i]
        slot = lattice.label_slot(i, S, lead_w, trail_w)
        rect = QRectF(slot.x0 * S, slot.y0 * S, slot.width * S, slot.height * S)
        style = styles[i]
        text_color = with_alpha(
            style["text_color"], int(style["text_alpha"] * open_amount))
        path = centered_text_path(node.label, font, fm, rect)
        # gfx 三件套：投影 → 描边 → 填充
        paint_text_triplet(
            painter, path, text_color,
            stroke_pen=stroke_pen,
            shadow_color=shadow_color,
            shadow_offset=shadow_offset)
        if icon_theme is not None:
            # 图元贴整行外边缘、与行垂直居中（槽宽=图元+内间距，文字槽已让位）
            whole = lattice.row_rect(i)
            row_cy = (whole.y0 + lattice.item_h / 2.0) * S
            gsize = icon_theme.glyph_size_screen
            _paint_glyph(painter, lead_name,
                         whole.x0 * S, row_cy - gsize / 2.0, gsize, text_color)
            _paint_glyph(painter, trail_name,
                         whole.x1 * S - gsize, row_cy - gsize / 2.0,
                         gsize, text_color)
    painter.restore()
