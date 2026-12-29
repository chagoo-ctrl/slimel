"""菜单黑盒的 Qt 薄视图（C6 起 SlimeMenu 的实现落在此处）。

视觉设计
--------
- MENU 状态下本体从圆形平滑变形为圆角矩形（shapes.py 按 menu_morph 插值顶点）。
- 眼睛移到上方居中，仍可跟踪指针。
- 面板无额外底色，直接使用身体的屏幕折射（lens）。
- 菜单项为纯文字：未选中暗色、选中亮色（无背景条）。
- 文字可读性：默认带深色描边（QPainterPath 路径化渲染），
  保证在任意折射背景上可读；可切换为投影或无效果，支持加粗/自定义字体族。
- 圆角矩形大小随菜单项数量自适应。

职责划分（阶段 C）：本类是菜单黑盒的**薄视图**——
* 节点树/页面栈/hover/busy 在 ``slime.ui.menu.model.MenuModel``（C2，零 Qt）；
* 面板/行/文字槽/命中几何在 ``slime.ui.box``（C3，零 Qt）；
* 开合/尺寸缓动状态机与点击分发在 ``slime.ui.menu.controller.MenuController``
  （C4，零 Qt），本类只在边界把 ctx 打包成输入快照/几何、消费对外意图；
* 文字绘制在 ``slime.ui.menu.menu_paint``（C5，真正消费 C1 样式内核），
  draw_text 只组装几何/字体/级联表后一行委托（M3.2：overlay 调用签名不变）。
对外方法/属性签名冻结（slime_ball、states、behavior、shapes 的调用不改）；
旧 ``from slime.menu import SlimeMenu`` 兼容路径统一并入 ``slime.legacy`` 门面。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, List, Optional, Tuple

from PySide6.QtCore import QPoint
from PySide6.QtGui import QFont, QFontMetrics, QPainter

from ...containers import menu_snapshot
from ...panels.panel_base import PanelBase

# C3：三段槽盒模型（面板尺寸/行矩形/命中），屏幕↔内部坐标只换算一次
from ..box import RowLattice, panel_half_size

# C1：样式级联（菜单绘制真正消费的纯数据规则表）
from ..style import menu_item_cascade

# C4：交互/动画状态机零 Qt，本类只做边界适配
from .controller import MenuController, MenuGeometry

# C5：菜单文字绘制（投影/描边/填充 + 伪状态取色 + 开合淡入）
from .menu_paint import paint_menu_text

# C2：结构模型（节点/页面栈/导航）零 Qt
from .model import MenuModel

# C0：菜单黑盒三端口——跨模块只读值经 MenuInput 快照传入，文字测量经 TextMeasurer
from .ports import FontMetricsMeasurer, MenuInput, MenuIntentKind

if TYPE_CHECKING:
    from slime_ball import SlimeBall

    from ...config import SlimeConfig

    # C8：图标主题只在注解里出现（运行时默认 None，不产生 Qt 依赖）
    from .icons import IconTheme


class SlimeMenu(PanelBase):
    def __init__(self, cfg: "SlimeConfig") -> None:
        self.cfg = cfg
        # 结构/导航状态（节点树、页面栈、hover、busy）归模型
        self.model = MenuModel()
        # 交互/动画状态机（开合度、关闭标志、显示尺寸缓动、点击分发）归控制器
        self.controller = MenuController(self.model)
        # C8：可选图标主题（默认 None=不带图标、外观零变更；注入 ICON_THEME 即出图标）
        self.icon_theme: "Optional[IconTheme]" = None
        # 字体惰性构建：记录 (字号, 加粗, 字体族) 签名，任一变化才重建 QFont
        self._font_sig = None
        self._font = QFont()
        self._fm = QFontMetrics(self._font)
        self._measurer = FontMetricsMeasurer(self._fm)
        self._ensure_font(cfg)

    # ---- 动画量兼容属性：委托到 controller（外部 eye/interaction/shapes/
    # slime_ball/form_controller 仍按旧名直接读写 open_amount/closing）----
    @property
    def open_amount(self) -> float:
        return self.controller.open_amount

    @open_amount.setter
    def open_amount(self, value: float) -> None:
        self.controller.open_amount = float(value)

    @property
    def closing(self) -> bool:
        return self.controller.closing

    @closing.setter
    def closing(self, flag: bool) -> None:
        self.controller.closing = bool(flag)

    @property
    def _disp_hw(self) -> Optional[float]:  # type: ignore[override]  # Qt 属性读写差异
        return self.controller._disp_hw

    @property
    def _disp_hh(self) -> Optional[float]:  # type: ignore[override]  # Qt 属性读写差异
        return self.controller._disp_hh

    # ---- 结构状态兼容属性：委托到 model（外部 slime_ball 仍按旧名读写）----
    @property
    def busy(self) -> bool:
        return self.model.busy

    @busy.setter
    def busy(self, flag: bool) -> None:
        self.model.busy = bool(flag)

    @property
    def hover_index(self) -> int:
        return self.model.hover_index

    @hover_index.setter
    def hover_index(self, value: int) -> None:
        self.model.hover_index = value

    @property
    def _page_stack(self):
        # slime_ball 关闭时会直接 .clear() 页面栈，返回模型内部同一列表以保持语义
        return self.model.stack

    def _ensure_font(self, cfg: "SlimeConfig") -> None:
        """惰性（重）构建字体（P2-13 + 9027/9028）：
        字号/加粗/字体族任一变化时重建，避免每帧构造 QFont。"""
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
        self._measurer = FontMetricsMeasurer(self._fm)

    # ---------- 菜单项管理（一行委托模型，签名冻结）----------
    def add_item(self, label: str, callback: Optional[Callable]) -> None:
        self.model.add_item(label, callback)

    def add_submenu(self, label: str, sub_items: List[Tuple[str, object]]) -> None:
        """添加子菜单项。sub_items 是 [(label, callback), ...]。
        点击后进入子页面，子页面自动追加「← 返回」项。"""
        self.model.add_submenu(label, sub_items)

    def clear(self) -> None:
        self.model.clear()

    def replace_root(self, root_items: List[Tuple[str, object]]) -> None:
        """重建根菜单条目，同时尽量保持当前所在的子菜单页面。
        用于动态内容刷新（如 brain 脚本启停后刷新 ✓/○ 标记）。"""
        self.model.replace_root(root_items)

    # ---------- 程序化页面导航 / 忙碌只读模式（委托）----------
    def goto_page(self, title: str, items: List[Tuple[str, object]], add_back: bool = True) -> None:
        """程序化进入一个子页面（等价于点击 submenu，但由代码驱动）。"""
        self.model.goto_page(title, items, add_back)

    def replace_page(self, title: str, items: List[Tuple[str, object]], add_back: bool = True) -> None:
        """原地替换当前页内容（确认页→安装中→结果页切换，不增加栈深度）。"""
        self.model.replace_page(title, items, add_back)

    def pop_page(self) -> None:
        """程序化返回上一页（等价于点「← 返回」）。"""
        self.model.pop_page()

    def set_busy(self, flag: bool) -> None:
        """开关忙碌只读模式：开启后禁悬停、handle_click 吞掉全部点击。"""
        self.model.set_busy(flag)

    def _visible_items(self):
        """当前页面显示的节点（根页面或子菜单页面）。"""
        return self.model.visible_nodes()

    # ---------- 开关（委托控制器）----------
    def open(self) -> None:
        self.controller.request_open()

    def close(self) -> None:
        self.controller.request_close()

    def is_active(self) -> bool:
        return self.controller.is_active()

    def toggle(self) -> None:
        self.controller.toggle()

    def hard_reset(self) -> None:
        """硬关闭：立即归零、停动画、清空页面栈（宿主演示入口，替代三行直写）。"""
        self.controller.hard_reset()

    # ---------- 每帧更新：边界打包 → 控制器推进 → 消费对外意图 ----------
    def _geometry(self, ctx: "SlimeBall", inp: MenuInput, target_hw: float, target_hh: float) -> MenuGeometry:
        """把 ctx/盒模型几何打包成控制器需要的纯值（内部坐标）。
        在尺寸缓动**之后**调用：中心 screen_offset 依赖本帧缓动后的显示尺寸。"""
        cx, cy = self.shape_center(ctx)
        item_h = self.cfg.ui.layout.item_height_screen / inp.S
        eye_area = item_h * self.cfg.ui.layout.eye_area_ratio
        return MenuGeometry(
            target_hw=target_hw,
            target_hh=target_hh,
            center_x=cx,
            center_y=cy,
            item_h=item_h,
            eye_area=eye_area,
            row_count=len(self._visible_items()),
        )

    def update(self, ctx: "SlimeBall", dt: float) -> None:
        inp = MenuInput.from_context(ctx)  # C0：跨模块只读值只在此取齐
        # 第一步：开合 + 显示尺寸缓动（目标尺寸随页面/文字宽度变化）
        thw, thh, _ = self.target_size(ctx)
        intents = self.controller.advance(inp, self.cfg.ui.layout, thw, thh)
        # 第二步：用缓动后的显示尺寸构建几何，再更新悬停（帧内顺序同历史）
        geometry = self._geometry(ctx, inp, thw, thh)
        self.controller.settle_hover(inp, self.cfg.ui.layout, geometry)
        # 消费意图：关闭动画归零 → 恢复开菜单前快照（不破坏 PanelBase.update 签名）
        for intent in intents:
            if intent.kind is MenuIntentKind.CLOSED_FINISHED:
                menu_snapshot.apply(ctx, getattr(ctx, "_menu_snapshot", {}))

    # ---------- 目标尺寸计算（内部坐标） ----------
    def target_size(self, ctx: "SlimeBall") -> Tuple[float, float, float]:
        """返回圆角矩形目标 (half_w, half_h, corner_r)，内部坐标。"""
        self._ensure_font(ctx.cfg)
        inp = MenuInput.from_context(ctx)
        S = inp.S
        pad = self.cfg.ui.layout.padding_screen / S
        item_h = self.cfg.ui.layout.item_height_screen / S
        eye_dx = inp.eye_dx  # 跨模块（眼睛）只读值，由输入快照传入
        min_hw = self.cfg.ui.layout.min_width_screen / S * 0.5
        rows = self._visible_items()
        max_text_w = 0
        for node in rows:
            w = self._measurer.advance_screen(node.label) / S
            max_text_w = max(max_text_w, w)  # type: ignore[assignment]  # 遗留：None/float/int 兼容
        # C3：面板半宽/半高公式收敛到 ui.box.panel_half_size（与历史逐字一致）
        lay = self.cfg.ui.layout
        hw, hh = panel_half_size(
            item_h=item_h,
            pad=pad,
            eye_dx=eye_dx,
            min_hw=min_hw,
            height_item_factor=lay.height_item_factor,
            height_pad_factor=lay.height_pad_factor,
            row_count=len(rows),
            max_label_w=max_text_w,
        )
        return hw, hh, 0.0

    def _hit_test(self, ctx: "SlimeBall", mx: float, my: float, S: float) -> int:
        # C3：行几何/命中统一由 RowLattice 计算（与绘制共用同一行矩形来源）
        hw, hh, _ = self.display_size(ctx)
        cx, cy = self.shape_center(ctx)
        item_h = self.cfg.ui.layout.item_height_screen / S
        eye_area = item_h * self.cfg.ui.layout.eye_area_ratio
        lattice = RowLattice(cx, cy, hw, hh, item_h, eye_area, len(self._visible_items()))
        return lattice.row_index_at(mx, my)

    def hit_test_screen(self, ctx: "SlimeBall", sx: float, sy: float) -> int:
        inp = MenuInput.from_context(ctx)
        mx, my = inp.screen_to_internal(sx, sy)
        return self._hit_test(ctx, mx, my, inp.S)

    # ---------- 点击处理：屏幕坐标换算后交控制器分发 ----------
    def handle_click(self, ctx: "SlimeBall", gpos: QPoint) -> bool:
        if not self.is_active():
            return False
        inp = MenuInput.from_context(ctx)
        mx, my = inp.screen_to_internal(gpos.x(), gpos.y())
        thw, thh, _ = self.target_size(ctx)
        geometry = self._geometry(ctx, inp, thw, thh)
        self.controller.click_at(mx, my, geometry)
        return True

    # ---------- 屏幕分辨率叠加自绘（C7：实现 OverlayParticipant）----------
    def overlay_active(self, ctx: "SlimeBall") -> bool:
        """菜单展开到可见即占据叠加层（绘制层另有 0.01 绘制门，二者之间不产生像素）。"""
        return self.is_active()

    def overlay_paint(self, painter: QPainter, ctx: "SlimeBall") -> None:
        """C5：组装几何/字体/级联表，绘制委托 menu_paint。"""
        self._ensure_font(ctx.cfg)
        cfg = ctx.cfg
        S = ctx.S
        hw, hh, _ = self.display_size(ctx)
        sx, sy = self.shape_center(ctx)
        # C3：行格在内部坐标建一次，绘制时统一乘 S（屏幕↔内部只换算一次）
        item_h_int = cfg.ui.layout.item_height_screen / S
        eye_area_int = item_h_int * cfg.ui.layout.eye_area_ratio
        rows = self._visible_items()
        lattice = RowLattice(sx, sy, hw, hh, item_h_int, eye_area_int, len(rows))
        # C1→C5：伪状态取色/描边/投影全部走样式级联（满额样式，淡入由绘制层乘 amt）
        cascade = menu_item_cascade(cfg.ui.theme)
        paint_menu_text(
            painter,
            nodes=rows,
            lattice=lattice,
            S=S,
            font=self._font,
            fm=self._fm,
            cascade=cascade,
            open_amount=self.open_amount,
            hover_index=self.hover_index,
            icon_theme=self.icon_theme,
        )

    def draw_text(self, painter: QPainter, ctx: "SlimeBall") -> None:
        """冻结名兼容（M3.2）：等价 overlay_paint，供旧调用点使用。"""
        self.overlay_paint(painter, ctx)
