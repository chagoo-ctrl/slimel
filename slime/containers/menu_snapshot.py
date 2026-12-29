"""菜单/表单打开前的运动状态快照（阶段 2.1，收敛 P-4 的 4 处重复）。

打开 MENU（右键或球内表单）前，需要暂存 7 个运动字段，关闭动画结束后原样
恢复，避免先掉回 IDLE 再吸附、压扁/拉长突变。历史上同一套 dict 的「抓 / 还原 /
清空」散落在 mousePress、FormController、menu.close 四处，字段一旦增删极易
漏改；此处统一为单一 capture/apply/clear，字段表只此一份。

Layer0 叶子：不 import 任何内部模块，只经 duck-typed ctx 读写。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Optional

if TYPE_CHECKING:
    from slime_ball import SlimeBall

# 快照字段表（唯一来源）：状态 + 粘墙法向 + 挤压/拉伸
SNAPSHOT_FIELDS = (
    "state",
    "stick_side",
    "stick_nx",
    "stick_ny",
    "squash",
    "squash_v",
    "stretch_amt",
)


def capture(ctx: "SlimeBall") -> Dict[str, object]:
    """抓取 ctx 当前 7 个运动字段，返回快照 dict。"""
    return {name: getattr(ctx, name) for name in SNAPSHOT_FIELDS}


def apply(ctx: "SlimeBall", snap: Optional[Dict[str, object]]) -> None:
    """把快照还原到 ctx；快照为空时回退到 _prev_state（与历史行为一致）。"""
    if snap:
        ctx.state = snap.get("state", ctx._prev_state)
        ctx.stick_side = snap.get("stick_side")
        ctx.stick_nx = snap.get("stick_nx", 0.0)
        ctx.stick_ny = snap.get("stick_ny", 0.0)
        ctx.squash = snap.get("squash", 0.0)
        ctx.squash_v = snap.get("squash_v", 0.0)
        ctx.stretch_amt = snap.get("stretch_amt", 0.0)
    else:
        ctx.state = ctx._prev_state


def clear(ctx: "SlimeBall") -> None:
    """清空快照（恢复完成或演示强制回 IDLE 时调用）。"""
    ctx._menu_snapshot = {}
