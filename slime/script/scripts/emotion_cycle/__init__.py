"""brain 型示例脚本：表情循环。

演示脚本系统的标准写法
----------------------
- ``update(ctx, dt)`` 每帧被 ScriptManager 调用（启用期间）；
- 通过 ``ctx.script_cfg.view(脚本id)`` 读取自身配置（值持久化、可被设置界面修改）；
- 只写**意图字段** ``ctx.expression``，不直接改几何（与内置 demo/wander 同构）；
- 可选生命周期钩子 ``on_enable`` / ``on_disable``。

renderer 当前支持的表情：'normal'（实心椭圆）、'squeeze'（眯眼）、'hollow'（空心）。
"""

import logging

log = logging.getLogger("slimel.script.emotion_cycle")

# 表情循环序列（与 slime/renderer.py 的 EXPR_* 对应）
_SEQUENCE = ("normal", "squeeze", "hollow")

# 模块级状态（脚本被加载一次，状态在帧之间保持；停用/启用时在钩子中复位）
_timer = 0.0
_index = 0


def on_enable(ctx):
    """启用时复位计时并立即显示第一个表情。"""
    global _timer, _index
    _timer = 0.0
    _index = 0
    ctx.expression = _SEQUENCE[0]
    log.info("表情循环已启用")


def on_disable(ctx):
    """停用时把表情复位为普通，避免停在眯眼/空心。"""
    ctx.expression = "normal"
    log.info("表情循环已停用")


def update(ctx, dt):
    """每帧推进计时器，到达间隔则切换到下一个表情。"""
    global _timer, _index
    cfg = ctx.script_cfg.view("emotion_cycle")
    interval = float(cfg.get("interval", 1.5))
    squeeze_on = bool(cfg.get("squeeze_enabled", True))

    _timer += dt
    if _timer < interval:
        return
    _timer = 0.0

    # 寻找下一个可用表情（跳过被配置关闭的 squeeze）
    for _ in range(len(_SEQUENCE)):
        _index = (_index + 1) % len(_SEQUENCE)
        expr = _SEQUENCE[_index]
        if expr == "squeeze" and not squeeze_on:
            continue
        ctx.expression = expr
        break
