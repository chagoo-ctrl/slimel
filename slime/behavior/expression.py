"""表情唯一收口（D5 最小实现，零行为变更）。

demo / 脚本 / 未来控制器都可直写 ``ctx.expression``，本模块只在行为链末尾
（所有控制器/脚本之后）做一次合法值兜底：非法/缺失值回退 normal，合法值
原样透传、不重写，保证第一版结果与历史完全一致。

未来加「状态联动表情 / 过渡动画」只改本文件与 render/layers/face.py，
这是表情的唯一挂点（见 docs/BEHAVIOR_GUIDE.md）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from slime_ball import SlimeBall

#: 合法表情集合（渲染层 face.py 只认识这三种）
VALID_EXPRESSIONS: set[str] = {"normal", "squeeze", "hollow"}
#: 非法/缺失时的兜底表情
DEFAULT_EXPRESSION: str = "normal"


def finalize_expression(ctx: "SlimeBall") -> None:
    """行为链末尾统一兜底：ctx.expression 非合法值时回退默认，合法值原样保留。"""
    expr = getattr(ctx, "expression", None)
    if expr not in VALID_EXPRESSIONS:
        ctx.expression = DEFAULT_EXPRESSION
