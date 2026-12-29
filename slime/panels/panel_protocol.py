"""面板协议：SlimeMenu 与 FormView 共同实现的显式接口。

历史上两个面板靠隐式鸭子类型被 states/shapes/eye/interaction 经
``ctx.active_panel()`` 多态使用，却没有任何地方声明「一个面板到底要提供
什么」。本模块用 :class:`typing.Protocol` 把这套隐式契约显式化：

    动画状态：open_amount（0=圆,1=完全展开）/ closing
    开关：    is_active() / open() / close() / update(ctx, dt)
    尺寸：    target_size(ctx) / display_size(ctx) -> (half_w, half_h, corner)
    避让：    screen_offset(ctx) -> (ox, oy)
    几何：    shape_center(ctx) -> (cx, cy) / eye_position(ctx) -> (ex, ey)

全部几何坐标均为「内部坐标」，绘制时由调用方乘 ctx.S 映射到窗口像素。
协议是结构化子类型（duck typing 的静态声明），面板类显式继承本类以表明
实现关系，运行期行为不变。Layer0：只依赖 typing，不 import 任何内部模块。
"""

from __future__ import annotations

from typing import Any, Protocol, Tuple, runtime_checkable


@runtime_checkable
class PanelProtocol(Protocol):
    """菜单 / 表单共同的面板协议。ctx 为 SlimeBall（鸭子类型，此处用 Any）。"""

    # ---- 动画状态（由实现类在 __init__ 中初始化为 float / bool）----
    open_amount: float
    closing: bool
    cfg: Any  # SlimeConfig，由实现类 __init__ 注入；Layer0 不 import config，故用 Any

    # ---- 开关与逐帧推进 ----
    def is_active(self) -> bool:
        """open_amount 是否大到可视为展开（>0.001）。"""
        ...

    def open(self) -> None:
        """开始打开动画（closing=False）。"""
        ...

    def close(self) -> None:
        """开始关闭动画（closing=True，open_amount 逐帧归零）。"""
        ...

    def update(self, ctx: Any, dt: float) -> None:
        """每帧推进开合 / 尺寸缓动 / 悬停；关闭动画结束时可经 ctx 恢复快照。"""
        ...

    # ---- 尺寸（内部坐标）----
    def target_size(self, ctx: Any) -> Tuple[float, float, float]:
        """当前页的目标 (half_w, half_h, corner_r)，会随项数/文字宽度突变。"""
        ...

    def display_size(self, ctx: Any) -> Tuple[float, float, float]:
        """缓动后的显示尺寸；轮廓/眼睛/文字/命中/膜变形一律用它而非 target_size。"""
        ...

    # ---- 屏幕避让与几何（内部坐标）----
    def screen_offset(self, ctx: Any) -> Tuple[float, float]:
        """为避免超出屏幕而向屏内偏移的 (ox, oy)，随 open_amount 缩放。"""
        ...

    def shape_center(self, ctx: Any) -> Tuple[float, float]:
        """面板形状实际中心 = 球心 + screen_offset。"""
        ...

    def eye_position(self, ctx: Any) -> Tuple[float, float]:
        """眼睛基准位置 (ex, ey)，随 morph 从常态位置插值到面板顶部眼睛区。"""
        ...


@runtime_checkable
class OverlayParticipant(Protocol):
    """blit 后屏幕分辨率叠加层的「自绘参与者」（C7 面板宿主化）。

    render/overlay 不再写死 ``if form else menu``：它只按登记顺序逐个询问
    ``overlay_active``，第一个激活的参与者用 ``overlay_paint`` 自绘后结束。
    菜单（SlimeMenu）与表单（FormController）各实现一份；未来史莱姆会话面板
    只需实现本协议并在 overlay 登记，宿主无需改动。
    """

    def overlay_active(self, ctx: Any) -> bool:
        """当前是否应由本参与者占据叠加层（同一时刻只允许一个激活者）。"""
        ...

    def overlay_paint(self, painter: Any, ctx: Any) -> None:
        """在已 begin 的屏幕分辨率 QPainter 上自绘（文字/表格/输入框对齐）。"""
        ...
