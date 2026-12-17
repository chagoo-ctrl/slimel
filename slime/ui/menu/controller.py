"""菜单交互/动画控制器（C4，纯逻辑、零 Qt、零绘制）。

C2 把「结构/导航」收进 :class:`~slime.ui.menu.model.MenuModel`，C3 把「几何」收进
:mod:`slime.ui.box`；本模块把最后一块散在 SlimeMenu 里的**状态机**收齐：

* 开合动画标量（open_amount 0→1 / closing）；
* 面板显示尺寸缓动（目标尺寸随页面突变，显示尺寸逐帧逼近并吸附）；
* 悬停高亮（忙碌只读时禁悬停、开合度不足阈值时不高亮、否则按盒模型命中）；
* 点击分发（子菜单进入 / 返回 / 叶子回调 / 点面板外请求关闭 / 忙碌吞点击）；
* 硬关闭（宿主演示入口要求立即归零、清栈、不播动画）。

控制器**只改自己持有的 model 与动画标量，不碰 QPainter、不碰宿主**：每帧所需的
跨模块值由 C0 的 :class:`MenuInput` 快照传入，视图把 ctx/盒模型算好的纯值打包成
:class:`MenuGeometry` 传入；需要宿主做的事以 C0 的 :class:`MenuIntent` 词汇返回，
由视图在既有时机执行（如关闭动画归零后恢复开菜单前快照），不改变 PanelBase.update
签名。

叶子动作沿用「混合制」：盒内导航由控制器/model 完成，叶子命令仍走注入的 callable
（返回 True=保持打开，其余=点击后关闭，None=禁用项无反应）。

Layer0：只依赖标准库与同层零 Qt 内核（model/box/config/panels 常量），不 import
QtGui/QtWidgets，不 import 任何业务模块。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, List, Optional, Tuple

from ...panels.panel_base import CLOSE_EPSILON
from ..box import RowLattice
from ..config import UILayout
from .model import MenuKind, MenuModel
from .ports import MenuIntent

if TYPE_CHECKING:
    from .ports import MenuInput

# ---- 乙表魔法数正名（C4 集中定义；语义不同，禁止互相合并）----
OPEN_CLOSED = 0.0       # 开合度：完全闭合（正圆）
OPEN_FULL = 1.0         # 开合度：完全展开（圆角矩形）
HOVER_NONE = -1         # 悬停哨兵：无任何行高亮
ACTIVE_EPSILON = 0.001  # is_active 判定阈值（开合度大于它才算展开）
DRAW_MIN_OPEN = 0.01    # 绘制门：开合度高于它才画文字（与 ACTIVE/CLOSE 阈值语义不同）
SIZE_SNAP_EPSILON = 0.15  # 尺寸缓动吸附阈值（内部坐标，约 0.3 屏幕像素）


@dataclass(frozen=True)
class MenuGeometry:
    """一帧几何输入（全部内部坐标、纯值）：视图用 ctx + 盒模型算好后传入。

    控制器不持有 ctx，因此凡随屏幕避让/配置变化的几何量都由视图在边界换算一次：
    目标半尺寸来自 ``target_size``，中心来自 ``PanelBase.shape_center``（含屏幕
    避让偏移），行高/眼睛区来自 layout，行数=当前页可见节点数。
    """

    target_hw: float    # 当前页目标半宽（切页会突变）
    target_hh: float    # 当前页目标半高
    center_x: float     # 面板形状中心 x（含 screen_offset）
    center_y: float     # 面板形状中心 y
    item_h: float       # 行高（内部坐标）
    eye_area: float     # 顶部眼睛区高度（内部坐标）
    row_count: int      # 当前页行数


class MenuController:
    """菜单状态机：持有 model 与动画标量，输入快照/几何，输出意图列表。"""

    def __init__(self, model: MenuModel) -> None:
        self.model = model
        self.open_amount: float = OPEN_CLOSED  # 0=正圆, 1=完全展开
        self.closing: bool = False
        # 平滑后的显示半尺寸（内部坐标）；None=尚未首帧对齐目标值
        self._disp_hw: Optional[float] = None
        self._disp_hh: Optional[float] = None

    # ---------- 显示尺寸读取（供视图的 PanelBase.display_size 委托）----------
    def display_half_size(self, geometry: MenuGeometry) -> Tuple[float, float]:
        """缓动后的显示 (半宽, 半高)；首帧未初始化时回退目标值（同历史 display_size）。"""
        if self._disp_hw is None or self._disp_hh is None:
            return geometry.target_hw, geometry.target_hh
        return self._disp_hw, self._disp_hh

    # ---------- 开关（对外语义与历史 open/close/toggle 逐字一致）----------
    def request_open(self) -> None:
        """开始/继续打开动画（历史 SlimeMenu.open）。"""
        self.closing = False

    def request_close(self) -> None:
        """请求播放关闭动画（历史 SlimeMenu.close）。"""
        self.closing = True

    def is_active(self) -> bool:
        """开合度大到可视为展开（阈值 ACTIVE_EPSILON，历史内联 > 0.001）。"""
        return self.open_amount > ACTIVE_EPSILON

    def toggle(self) -> None:
        """展开中且未在关闭则请求关闭，否则请求打开（历史 SlimeMenu.toggle）。"""
        if self.is_active() and not self.closing:
            self.request_close()
        else:
            self.request_open()

    def hard_reset(self) -> None:
        """硬关闭：立即归零、停动画、清空页面栈（宿主演示入口，等价历史三行直写）。

        刻意**不**重置 busy、**不**播动画、**不**发 CLOSED_FINISHED——与历史
        ``open_amount=0; closing=False; _page_stack.clear()`` 逐字一致；快照清理由
        宿主在调用处自行负责。
        """
        self.open_amount = OPEN_CLOSED
        self.closing = False
        self.model.stack.clear()

    # ---------- 内部小工具 ----------
    def _lattice(self, geometry: MenuGeometry) -> RowLattice:
        """用当前显示半尺寸 + 传入几何构造行格（命中与绘制共用同一来源）。"""
        hw, hh = self.display_half_size(geometry)
        return RowLattice(
            geometry.center_x, geometry.center_y, hw, hh,
            geometry.item_h, geometry.eye_area, geometry.row_count)

    # ---------- 每帧推进（两步：先动画缓动，再悬停；顺序与历史 update 逐字一致）----------
    def advance(
        self,
        inp: "MenuInput",
        layout: UILayout,
        target_hw: float,
        target_hh: float,
    ) -> List[MenuIntent]:
        """第一步：开合缓动（关闭归零发 CLOSED_FINISHED）+ 显示尺寸缓动吸附。

        必须先于 :meth:`settle_hover`：悬停命中用的面板中心（screen_offset）依赖
        **本帧**缓动后的显示尺寸，故几何要在本步之后再由视图构建。
        """
        intents: List[MenuIntent] = []
        ds = inp.dt_scale
        speed = min(1.0, layout.open_anim_speed * ds)
        if self.closing:
            self.open_amount += (OPEN_CLOSED - self.open_amount) * speed
            if self.open_amount < CLOSE_EPSILON:
                self.open_amount = OPEN_CLOSED
                self.closing = False
                self.model.busy = False
                self.model.stack.clear()  # 关闭后回到根页面
                intents.append(MenuIntent.closed_finished())
        else:
            self.open_amount += (OPEN_FULL - self.open_amount) * speed
        # 显示尺寸逐帧朝当前页目标缓动（解决切页时 hw/hh 突变）
        if self._disp_hw is None:
            self._disp_hw, self._disp_hh = target_hw, target_hh
        else:
            ksize = min(1.0, layout.size_anim_speed * ds)
            self._disp_hw += (target_hw - self._disp_hw) * ksize
            self._disp_hh += (target_hh - self._disp_hh) * ksize
            # 剩余不足吸附阈值即直接到位，避免无限渐近
            if abs(target_hw - self._disp_hw) < SIZE_SNAP_EPSILON:
                self._disp_hw = target_hw
            if abs(target_hh - self._disp_hh) < SIZE_SNAP_EPSILON:
                self._disp_hh = target_hh
        return intents

    def settle_hover(
        self,
        inp: "MenuInput",
        layout: UILayout,
        geometry: MenuGeometry,
    ) -> None:
        """第二步：按缓动后的几何更新悬停行（忙碌/开合度不足时强制无高亮）。"""
        if self.model.busy:
            self.model.hover_index = HOVER_NONE
        elif self.open_amount > layout.hover_open_threshold:
            self.model.hover_index = self._lattice(geometry).row_index_at(
                inp.cursor_mx, inp.cursor_my)
        else:
            self.model.hover_index = HOVER_NONE

    # ---------- 点击分发 ----------
    def click_at(
        self,
        mx: float,
        my: float,
        geometry: MenuGeometry,
    ) -> List[MenuIntent]:
        """对内部坐标 (mx, my) 分发一次左键点击，返回对外意图（当前恒为空）。

        调用前视图已用 is_active 把关；忙碌只读时吞掉全部点击（不导航、不关闭）。
        命中行按 node.kind 分发；点面板外（idx=-1）请求关闭。叶子回调返回 True
        表示保持打开，其余关闭；callback 为 None 的禁用项无反应。
        """
        if self.model.busy:
            return []
        idx = self._lattice(geometry).row_index_at(mx, my)
        if idx < 0:
            self.request_close()
            return []
        nodes = self.model.visible_nodes()
        node = nodes[idx]
        if node.kind is MenuKind.SUBMENU:
            self.model.enter_submenu(node)
            return []
        if node.kind is MenuKind.BACK:
            self.model.go_back()
            return []
        cb = node.callback
        if cb is None:
            return []
        keep_open = cb() is True
        if not keep_open:
            self.request_close()
        return []
