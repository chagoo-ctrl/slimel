"""菜单黑盒的三个边界端口（C0 立端口，零行为变更）。

黑盒原则：菜单模块只依赖自己的配置切片（``cfg.ui.*``）与更底层的 gfx；凡是要读
宿主（SlimeBall）或其它模块的只读值，一律在本文件唯一的适配点取齐、打包成不可变
输入快照 :class:`MenuInput` 传入，菜单内部不再直接伸手进 ``ctx`` 的私有字段，也不
反向 import 宿主/眼睛等业务模块。向外的动作以 :class:`MenuIntent` 词汇表达（C0 只
定义，C4 控制器才真正发射）；文字测量经 :class:`TextMeasurer` 抽象，便于布局层脱离
QFontMetrics 做纯逻辑单测。

Layer0：运行时只依赖标准库（QFontMetrics 仅出现在类型注解、TYPE_CHECKING 下导入），
不 import 任何 slime.* 模块；宿主以鸭子类型（Any）传入，运行期取值方式与历史逐字一致。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    # 仅注解使用：文件顶部有 from __future__ import annotations，注解不求值，
    # 运行时不 import QtGui，保证 ports/控制器可做零 Qt 纯逻辑单测。
    from PySide6.QtGui import QFontMetrics


@dataclass(frozen=True)
class MenuInput:
    """菜单每帧/每次点击所需的「跨模块只读值」不可变快照（内部坐标）。

    坐标口径与历史实现逐字一致：内部坐标 = (屏幕像素 - 球心窗口坐标) / S。
    本类是唯一允许读取宿主内部字段（``_cursor_pos`` 等）与跨模块配置
    （眼睛 ``eye_dx_screen``）的地方，菜单其余代码只读本快照。
    """

    S: float                 # 内部坐标 -> 屏幕像素的缩放（ctx.S）
    dt_scale: float          # 帧时长归一化系数（ctx.dt_scale）
    origin_x: float          # 球心窗口 x（ctx.x()）
    origin_y: float          # 球心窗口 y（ctx.y()）
    cursor_mx: float         # 指针相对球心的内部 x
    cursor_my: float         # 指针相对球心的内部 y
    eye_dx: float            # 双眼半距（内部坐标，来自眼睛模块配置 eye_dx_screen）

    @classmethod
    def from_context(cls, ctx: Any) -> "MenuInput":
        """从宿主快照取值（唯一适配点；公式搬自 menu.update/hit_test/target_size）。"""
        scale = ctx.S
        cursor = ctx._cursor_pos
        mx = (cursor.x() - ctx.x()) / scale
        my = (cursor.y() - ctx.y()) / scale
        return cls(
            S=scale,
            dt_scale=ctx.dt_scale,
            origin_x=ctx.x(),
            origin_y=ctx.y(),
            cursor_mx=mx,
            cursor_my=my,
            eye_dx=ctx.cfg.eye_dx_screen / scale,
        )

    def screen_to_internal(self, sx: float, sy: float) -> "tuple[float, float]":
        """屏幕像素坐标 -> 相对球心的内部坐标（命中检测用）。"""
        return (sx - self.origin_x) / self.S, (sy - self.origin_y) / self.S


@runtime_checkable
class TextMeasurer(Protocol):
    """文字宽度测量端口：返回字符串在屏幕像素下的前进宽度。"""

    def advance_screen(self, text: str) -> float:
        """text 的水平前进宽度（屏幕像素）。"""
        ...


class FontMetricsMeasurer:
    """QFontMetrics 的 TextMeasurer 适配器（菜单默认实现）。"""

    def __init__(self, fm: QFontMetrics) -> None:
        self._fm = fm

    def advance_screen(self, text: str) -> float:
        return float(self._fm.horizontalAdvance(text))


class MenuIntentKind(Enum):
    """菜单向宿主表达的对外动作种类（C0 定义词汇，C4 控制器发射）。"""

    CLOSE_REQUESTED = auto()    # 请求开始关闭动画（等价历史 self.close() 的对外语义）
    CLOSED_FINISHED = auto()    # 关闭动画归零、需宿主恢复开菜单前快照


@dataclass(frozen=True)
class MenuIntent:
    """不可变输出意图：菜单不直接改宿主，而是产出意图交由宿主/控制器执行。"""

    kind: MenuIntentKind

    @staticmethod
    def close_requested() -> "MenuIntent":
        return MenuIntent(MenuIntentKind.CLOSE_REQUESTED)

    @staticmethod
    def closed_finished() -> "MenuIntent":
        return MenuIntent(MenuIntentKind.CLOSED_FINISHED)
