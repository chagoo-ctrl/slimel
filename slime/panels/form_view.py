"""史莱姆球内「表单 / 可编辑表格」视图（供所有脚本复用，仅依赖 PySide6）。

设计目标
--------
脚本通过 ctx.request_table / ctx.request_input 请求用户输入时，不再弹系统窗口，
而是让史莱姆本体像菜单一样变形成圆角矩形面板，在身体内直接绘制：标题 + 表头 +
若干数据行 + 底栏「同一行左确认 / 右取消」。可编辑格由 slime_ball 覆盖一个真实
QLineEdit 负责打字（自带中文输入法/光标/复制粘贴），本类只负责布局、命中、滚动、
绘制与数值校验，不直接持有任何 Qt 输入控件，保持可单测、零第三方依赖。

与 SlimeMenu 共用同一套「面板协议」，使 states/shapes/eye/interaction 无需区分
当前是菜单还是表单：
    open_amount / closing / is_active() / open() / close() / update(ctx,dt)
    display_size(ctx) -> (half_w, half_h, 0)
    shape_center(ctx) -> (cx, cy)
    eye_position(ctx) -> (ex, ey)

列类型 kind：
    'str'   只读文本（request_table 历史语义）
    'int'   可编辑整数
    'float' 可编辑浮点（确认时保留 2 位）
    'text'  可编辑自由文本（request_input 使用，支持中文）
坐标约定与 menu.py 一致：几何一律用「内部坐标」，绘制时由调用方乘 ctx.S 映射到
窗口像素（内部 (0,0) 即窗口左上角，中心为 cx,cy）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen

from ..gfx.paint_kit import paint_text_triplet
from ..gfx.pen import rounded_pen

# F3/F4/F5：文字路径、圆角笔、投影→描边→填充三件套统一取自 gfx（与 menu 共用）
from ..gfx.text_path import aligned_text_path
from .panel_base import CLOSE_EPSILON, PanelBase

if TYPE_CHECKING:
    from slime_ball import SlimeBall

    from ..config import SlimeConfig

# 可编辑列类型集合
EDITABLE_KINDS = ("int", "float", "text")
# 数值列最小内容宽度（内部坐标，保证 3~4 个数字可容纳）
_NUM_MIN_W = 11.0
_TEXT_MIN_W = 9.0


class FormView(PanelBase):
    def __init__(self, cfg: "SlimeConfig") -> None:
        self.cfg = cfg
        # ---- 数据模型 ----
        self.title = ""
        self.columns: list = []  # [(key, header, kind)]
        self.model: list = []  # list[dict]，值统一为字符串
        self.n_rows = 0
        self.edit_cells: list = []  # 可编辑 (r, c)，按行优先排序，供 Tab 跳转
        self._editable: set = set()  # set of (r,c)
        # ---- 交互状态 ----
        self.scroll = 0  # 数据区第一行可见下标
        self.focus = None  # 当前编辑格 (r,c)
        self.hover_btn = None  # 'confirm' / 'cancel' / None
        self.hover_cell = None  # 悬停的可编辑格 (r,c) / None
        self.error = ""  # 校验错误提示（内联显示，不关闭面板）
        # ---- 面板协议动画状态（与 SlimeMenu 同口径） ----
        self.open_amount = 0.0
        self.closing = False
        self._disp_hw = None
        self._disp_hh = None
        # ---- 字体惰性构建（与菜单同一签名） ----
        self._font_sig = None
        self._font = QFont()
        self._fm = QFontMetrics(self._font)
        self._ensure_font(cfg)

    # ==================== 数据装载 / 复位 ====================
    def set_form(self, title: str, columns: List[Tuple[str, str, str]], rows: List[Dict[str, Any]]) -> None:
        """装载一个表单。columns=[(key,header,kind)]；rows=list[dict]。
        所有值统一字符串化存入 model，可编辑列登记到 edit_cells。"""
        self.title = str(title)
        self.columns = [(k, str(h), (kd if kd else "str")) for k, h, kd in columns]
        self.model = []
        for row in rows:
            self.model.append({key: ("" if row.get(key) is None else str(row.get(key))) for key, _, _ in self.columns})
        self.n_rows = len(self.model)
        self._editable = set()
        self.edit_cells = []
        for r in range(self.n_rows):
            for c, (_, _, kind) in enumerate(self.columns):
                if kind in EDITABLE_KINDS:
                    self._editable.add((r, c))
                    self.edit_cells.append((r, c))
        self.scroll = 0
        self.focus = self.edit_cells[0] if self.edit_cells else None
        self.error = ""
        self.hover_btn = None
        self.hover_cell = None
        self._disp_hw = self._disp_hh = None
        self.open()

    def is_editable(self, r: int, c: int) -> bool:
        return (r, c) in self._editable

    def cell_text(self, r: int, c: int) -> str:
        key = self.columns[c][0]
        return self.model[r].get(key, "")

    def set_cell_text(self, r: int, c: int, text: str) -> None:
        self.model[r][self.columns[c][0]] = text

    # ==================== 面板协议（与 SlimeMenu 对齐） ====================
    def _ensure_font(self, cfg: "SlimeConfig") -> None:
        sig = (cfg.ui.theme.font_size_screen, cfg.ui.theme.font_bold, cfg.ui.theme.font_family)
        if sig == self._font_sig:
            return
        self._font_sig = sig  # type: ignore[assignment]  # 遗留：None/float/int 兼容
        font = QFont()
        font.setPixelSize(int(cfg.ui.theme.font_size_screen))
        font.setBold(bool(cfg.ui.theme.font_bold))
        if cfg.ui.theme.font_family:
            font.setFamily(cfg.ui.theme.font_family)
        self._font = font
        self._fm = QFontMetrics(font)

    def open(self) -> None:
        self.closing = False

    def close(self) -> None:
        self.closing = True

    def is_active(self) -> bool:
        return self.open_amount > 0.001

    def _visible_count(self) -> int:
        return max(1, min(int(self.cfg.ui.layout.form_max_visible_rows), self.n_rows))

    def _max_scroll(self) -> int:
        return max(0, self.n_rows - self._visible_count())

    # ---- 行带（自上而下的横向区段）几何，内部坐标，单位行高 ----
    def _bands(self) -> List[Tuple[str, float]]:
        """返回 [(kind, 行高系数)]，顺序即自上而下。"""
        rh = 1.0
        bands = [("title", 0.95), ("header", rh)]
        vis = self._visible_count()
        for i in range(vis):
            bands.append(("data", rh))
        if self.n_rows > vis:
            bands.append(("scrollhint", 0.62))
        if self.error:
            bands.append(("error", 0.8))
        bands.append(("buttons", 1.15))
        return bands

    def _col_widths(self, ctx: "SlimeBall") -> List[float]:
        """各列内容宽度（内部坐标）。"""
        S = ctx.S
        widths = []
        for c, (_, header, kind) in enumerate(self.columns):
            w = self._fm.horizontalAdvance(header) / S
            for r in range(self.n_rows):
                w = max(w, self._fm.horizontalAdvance(self.cell_text(r, c)) / S)
            floor = _NUM_MIN_W if kind in ("int", "float") else _TEXT_MIN_W
            # 左右各留约 1 内部像素内边距
            widths.append(max(w + 2.0, floor))
        return widths

    def _content_width(self, ctx: "SlimeBall") -> float:
        """面板内容宽度：列宽之和，与标题/滚动/错误等整行文字宽度取最大。"""
        S = ctx.S
        col_w = sum(self._col_widths(ctx))
        extra = [self.title]
        if self.n_rows > self._visible_count():
            extra.append(f"▲ 1-{self.n_rows}/{self.n_rows} ▼")
        if self.error:
            extra.append("⚠ " + self.error)
        text_w = max((self._fm.horizontalAdvance(t) / S for t in extra), default=0.0)
        return max(col_w, text_w)

    def target_size(self, ctx: "SlimeBall") -> Tuple[float, float, float]:
        """目标面板半宽/半高（内部坐标）。"""
        self._ensure_font(ctx.cfg)
        S = ctx.S
        row_h = self.cfg.ui.layout.form_row_height_screen / S
        pad = self.cfg.ui.layout.padding_screen / S
        eye_dx = self.cfg.eye_dx_screen / S
        min_hw = self.cfg.ui.layout.min_width_screen / S * 0.5
        content_w = self._content_width(ctx)
        hw = max(content_w * 0.5 + pad, eye_dx + pad, min_hw)
        eye_area = (self.cfg.ui.layout.item_height_screen / S) * self.cfg.ui.layout.eye_area_ratio
        content_h = sum(h for _, h in self._bands()) * row_h
        # 与菜单同口径：眼睛区 + 内容（半高）+ 上下 padding
        hh = eye_area * 0.5 + content_h * 0.5 + pad * self.cfg.ui.layout.height_pad_factor
        return hw, hh, 0.0

    def update(self, ctx: "SlimeBall", dt: float) -> None:
        """每帧：开/合动画 + 尺寸缓动 + 悬停高亮。"""
        self._ensure_font(ctx.cfg)
        ds = ctx.dt_scale
        if self.closing:
            self.open_amount += (0.0 - self.open_amount) * min(1.0, self.cfg.ui.layout.open_anim_speed * ds)
            if self.open_amount < CLOSE_EPSILON:
                self.open_amount = 0.0
                self.closing = False
        else:
            self.open_amount += (1.0 - self.open_amount) * min(1.0, self.cfg.ui.layout.open_anim_speed * ds)
        thw, thh, _ = self.target_size(ctx)
        if self._disp_hw is None:
            self._disp_hw, self._disp_hh = thw, thh
        else:
            k = min(1.0, self.cfg.ui.layout.size_anim_speed * ds)
            self._disp_hw += (thw - self._disp_hw) * k
            self._disp_hh += (thh - self._disp_hh) * k  # type: ignore[operator]  # None 兜底运算
        # 悬停检测（按钮 + 可编辑格）
        self.hover_btn = None
        self.hover_cell = None
        if self.open_amount > self.cfg.ui.layout.hover_open_threshold:
            mx = (ctx._cursor_pos.x() - ctx.x()) / ctx.S
            my = (ctx._cursor_pos.y() - ctx.y()) / ctx.S
            hit = self.hit_test(ctx, mx, my)
            if hit == "confirm" or hit == "cancel":
                self.hover_btn = hit
            elif isinstance(hit, tuple) and hit[0] == "cell":
                _, r, c = hit
                if self.is_editable(r, c):
                    self.hover_cell = (r, c)  # type: ignore[assignment]  # 遗留：None/float/int 兼容

    # ---- 屏幕边缘避让（与 menu.screen_offset 同公式） ----
    def _geometry(self, ctx: "SlimeBall") -> Dict[str, Any]:
        """计算面板内各元素的内部坐标矩形，供绘制/命中/输入框定位共用。
        返回 dict：panel(QRectF)、cols[x 边界]、bands[(kind,y0,y1)]、
        cells {(r,c):QRectF}、btn_confirm/btn_cancel(QRectF)。"""
        S = ctx.S
        row_h = self.cfg.ui.layout.form_row_height_screen / S
        hw, hh, _ = self.display_size(ctx)
        cx, cy = self.shape_center(ctx)
        col_w = self._col_widths(ctx)
        panel_w = self._content_width(ctx)
        x0 = cx - panel_w / 2.0  # 面板左右边界（容纳整行提示文字）
        col_total = sum(col_w)
        col_x0 = cx - col_total / 2.0  # 列块在面板内水平居中
        # 纵向：眼睛区之下开始排内容
        item_h = self.cfg.ui.layout.item_height_screen / S
        eye_area = item_h * self.cfg.ui.layout.eye_area_ratio
        # 内容从眼睛区下方再留 0.15 行高间隙，避免标题贴着眼睛
        top = cy - hh + eye_area * 0.5 + row_h * 0.15
        bands = []
        y = top
        data_slots: list = []  # 可见数据槽对应的实际行号
        for kind, f in self._bands():
            y1 = y + f * row_h
            bands.append((kind, y, y1))
            if kind == "data":
                data_slots.append(len(data_slots))
            y = y1
        # 列边界（列块在面板内居中）
        col_x = [col_x0]
        for w in col_w:
            col_x.append(col_x[-1] + w)
        cells = {}
        data_band_idx = [i for i, (k, _, _) in enumerate(bands) if k == "data"]
        for slot, bi in enumerate(data_band_idx):
            r = self.scroll + slot
            if r >= self.n_rows:
                break
            _, by0, by1 = bands[bi]
            for c in range(len(self.columns)):
                cells[(r, c)] = QRectF(col_x[c], by0, col_w[c], by1 - by0)
        btns = {}
        for kind, by0, by1 in bands:
            if kind == "buttons":
                mid = cx
                btns["confirm"] = QRectF(x0, by0, mid - x0, by1 - by0)
                btns["cancel"] = QRectF(mid, by0, (x0 + panel_w) - mid, by1 - by0)
        panel = QRectF(x0, top - row_h * 0.2, panel_w, y - top + row_h * 0.2)
        return {"panel": panel, "col_x": col_x, "bands": bands, "cells": cells, "buttons": btns}

    # ==================== 命中 / 滚动 / 焦点跳转 ====================
    def hit_test(self, ctx: "SlimeBall", mx: float, my: float) -> Any:
        """内部坐标命中：'confirm'/'cancel' 或 ('cell',r,c) 或 None。"""
        geo = self._geometry(ctx)
        btns = geo["buttons"]
        for name, rect in btns.items():
            if rect.contains(mx, my):
                return name
        for (r, c), rect in geo["cells"].items():
            if rect.contains(mx, my):
                return ("cell", r, c)
        return None

    def wheel(self, steps: int) -> None:
        """滚轮翻数据行（steps 上正下负，与滚轮角度方向一致由调用方归一）。"""
        if self.n_rows <= self._visible_count():
            self.scroll = 0
            return
        self.scroll = max(0, min(self._max_scroll(), self.scroll - steps))

    def move_focus(self, direction: int) -> Optional[Tuple[int, int]]:
        """在可编辑格之间按行优先循环跳转，返回新的 (r,c)（无可编辑格返回 None）。"""
        if not self.edit_cells:
            return None
        if self.focus is None:
            self.focus = self.edit_cells[0]
        else:
            try:
                idx = self.edit_cells.index(self.focus)
            except ValueError:
                idx = -1
            idx = (idx + direction) % len(self.edit_cells)
            self.focus = self.edit_cells[idx]
        # 跳到的格若不在可见窗口内，自动滚动使其可见
        r = self.focus[0]  # type: ignore[index]  # None 兜底索引
        if r < self.scroll:
            self.scroll = r
        elif r >= self.scroll + self._visible_count():
            self.scroll = r - self._visible_count() + 1
        return self.focus

    # ==================== 校验 / 取值 ====================
    def read_values(self) -> List[Dict[str, Any]]:
        """按列类型把 model 转成 list[dict]；非法时抛 ValueError（中文信息），
        并把焦点定位到第一个非法格，便于 slime_ball 直接进入该格修正。"""
        out = []
        for r in range(self.n_rows):
            row = {}
            for c, (key, header, kind) in enumerate(self.columns):
                txt = self.cell_text(r, c).strip()
                if kind == "int":
                    try:
                        if txt == "":
                            raise ValueError
                        row[key] = int(float(txt))
                    except (TypeError, ValueError):
                        self.focus = (r, c)  # type: ignore[assignment]  # 遗留：None/float/int 兼容
                        raise ValueError(f"第 {r + 1} 行「{header}」需为整数，当前：{txt or '空'}")
                elif kind == "float":
                    try:
                        if txt == "":
                            raise ValueError
                        row[key] = round(float(txt), 2)  # type: ignore[assignment]  # 遗留：None/float/int 兼容
                    except (TypeError, ValueError):
                        self.focus = (r, c)  # type: ignore[assignment]  # 遗留：None/float/int 兼容
                        raise ValueError(f"第 {r + 1} 行「{header}」需为数字，当前：{txt or '空'}")
                else:
                    row[key] = txt  # type: ignore[assignment]  # 遗留：None/float/int 兼容
            out.append(row)
        return out

    def editor_rect_screen(self, ctx: "SlimeBall") -> Optional[QRectF]:
        """当前 focus 可编辑格在「窗口像素坐标」下的 QRectF（供 QLineEdit 定位）。"""
        if not self.focus:
            return None
        geo = self._geometry(ctx)
        rect = geo["cells"].get(self.focus)
        if rect is None:
            return None
        S = ctx.S
        return QRectF(rect.x() * S, rect.y() * S, rect.width() * S, rect.height() * S).adjusted(1.0, 1.0, -1.0, -1.0)

    # ==================== 绘制（屏幕分辨率 painter） ====================
    def _text_path(self, text: str, rect: QRectF, align: int = Qt.AlignmentFlag.AlignCenter) -> QPainterPath:
        # F3：实现下沉到 gfx.text_path.aligned_text_path（与 menu 共用）
        return aligned_text_path(text, self._font, self._fm, rect, align)

    def _draw_text(
        self, painter: QPainter, text: str, rect_s: QRectF, color: QColor, align: int = Qt.AlignmentFlag.AlignCenter
    ) -> None:
        if not text:
            return
        path = self._text_path(text, rect_s, align)
        # 描边保证任意折射背景上可读（沿用菜单描边色/宽；F4 圆角笔走 gfx.pen）
        cfg = self.cfg
        stroke_pen = None
        if cfg.ui.theme.text_stroke_enabled and cfg.ui.theme.text_stroke_width_screen > 0:
            stroke_pen = rounded_pen(
                cfg.ui.theme.text_stroke_color,
                cfg.ui.theme.text_stroke_width_screen,
                int(cfg.ui.theme.text_stroke_alpha),
            )
        # F5：描边 → 填充（表单无投影层），与 menu 共用同一三件套
        paint_text_triplet(painter, path, color, stroke_pen=stroke_pen)

    def paint(self, painter: QPainter, ctx: "SlimeBall") -> None:
        if self.open_amount <= 0.01:
            return
        self._ensure_font(ctx.cfg)
        cfg = self.cfg
        amt = self.open_amount
        S = ctx.S
        geo = self._geometry(ctx)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        def col(rgb: Tuple[int, int, int], mul: float = 1.0) -> QColor:
            r, g, b = rgb
            return QColor(r, g, b, int(255 * mul * amt))

        nr, ng, nb = cfg.ui.theme.text_color_normal
        hr, hg, hb = cfg.ui.theme.text_color_hover
        grid_pen = QPen(QColor(210, 228, 255, int(255 * cfg.ui.theme.form_grid_alpha * amt)))
        grid_pen.setWidthF(1.0)

        # 1) 可编辑格浅底（让用户一眼看出哪些能改）
        er, eg, eb = cfg.ui.theme.form_edit_fill
        edit_brush = QBrush(QColor(er, eg, eb, int(255 * cfg.ui.theme.form_edit_fill_alpha * amt)))
        for (r, c), rect in geo["cells"].items():
            if self.is_editable(r, c):
                rs = QRectF(rect.x() * S, rect.y() * S, rect.width() * S, rect.height() * S).adjusted(
                    1.0, 1.0, -1.0, -1.0
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(edit_brush)
                painter.drawRoundedRect(rs, 3.0, 3.0)
                painter.setBrush(Qt.BrushStyle.NoBrush)

        # 2) 网格线：表头下横线 + 各数据行分隔 + 列竖线（仅表头/数据区）
        painter.setPen(grid_pen)
        col_x = geo["col_x"]
        data_rects = [rt for (r, c), rt in geo["cells"].items()]
        if data_rects:
            minx = min(rt.x() for rt in data_rects) * S
            maxx = max(rt.right() for rt in data_rects) * S
            for kind, y0, y1 in geo["bands"]:
                if kind in ("header", "data", "buttons"):
                    yy = y0 * S
                    painter.drawLine(int(minx), int(yy), int(maxx), int(yy))
            # 列竖线（贯穿表头 + 数据区）
            header_band = [b for b in geo["bands"] if b[0] == "header"]
            data_band = [b for b in geo["bands"] if b[0] == "data"]
            if header_band and data_band:
                ytop = header_band[0][1] * S
                ybot = data_band[-1][2] * S
                for bx in col_x[1:-1]:
                    painter.drawLine(int(bx * S), int(ytop), int(bx * S), int(ybot))

        # 3) 文字：标题 / 表头 / 单元格
        for kind, y0, y1 in geo["bands"]:
            rect_s = QRectF(geo["panel"].left() * S, y0 * S, geo["panel"].width() * S, (y1 - y0) * S)
            if kind == "title":
                self._draw_text(painter, self.title, rect_s, col((hr, hg, hb)))
            elif kind == "header":
                for c, (_, header, _) in enumerate(self.columns):
                    cr = QRectF(col_x[c] * S, y0 * S, (col_x[c + 1] - col_x[c]) * S, (y1 - y0) * S)
                    self._draw_text(painter, header, cr, col((hr, hg, hb), 0.95))
            elif kind == "data":
                pass  # 单元格在下面统一画
            elif kind == "scrollhint":
                lo = self.scroll + 1
                hi = min(self.n_rows, self.scroll + self._visible_count())
                self._draw_text(painter, f"▲ {lo}-{hi}/{self.n_rows} ▼", rect_s, col((nr, ng, nb), 0.8))
            elif kind == "error":
                self._draw_text(painter, "⚠ " + self.error, rect_s, QColor(255, 120, 120, int(255 * amt)))
        # 单元格内容（正在编辑的格交给 QLineEdit 显示，这里跳过避免重影）
        for (r, c), rect in geo["cells"].items():
            if self.focus == (r, c):
                continue
            cr = QRectF(rect.x() * S, rect.y() * S, rect.width() * S, rect.height() * S)
            kind = self.columns[c][2]
            align = Qt.AlignmentFlag.AlignLeft if kind == "str" else Qt.AlignmentFlag.AlignCenter
            self._draw_text(painter, self.cell_text(r, c), cr, col((nr, ng, nb)), align)

        # 4) 底栏：同一行左确认 / 右取消，悬停高亮 + 中间分隔
        btns = geo["buttons"]
        if "confirm" in btns:
            cf = btns["confirm"].translated(0, 0)
            cr = QRectF(cf.x() * S, cf.y() * S, cf.width() * S, cf.height() * S)
            hovered = self.hover_btn == "confirm"
            if hovered:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(QColor(120, 220, 150, int(70 * amt))))
                painter.drawRoundedRect(cr, 4.0, 4.0)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            self._draw_text(painter, "✓ 确认", cr, col((hr, hg, hb)) if hovered else col((nr, ng, nb)))
        if "cancel" in btns:
            cf = btns["cancel"]
            cr = QRectF(cf.x() * S, cf.y() * S, cf.width() * S, cf.height() * S)
            hovered = self.hover_btn == "cancel"
            if hovered:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(QColor(255, 130, 130, int(70 * amt))))
                painter.drawRoundedRect(cr, 4.0, 4.0)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            self._draw_text(painter, "✗ 取消", cr, col((hr, hg, hb)) if hovered else col((nr, ng, nb)))
        painter.restore()
