"""tool 型示例脚本：粒子迸发。

演示脚本系统的标准写法
----------------------
- ``run(ctx)`` 在用户点击菜单项时执行一次，跑完即结束（不参与每帧循环）；
- 通过 ``ctx.script_cfg.view(脚本id)`` 读取自身配置；
- 调用主程序公开能力：``ctx.particles.emit``（发射粒子）、``ctx.add_ripple``。

注意粒子坐标使用悬浮球的**内部坐标**（窗口像素 / pixel_scale），球心为
(ctx.cx, ctx.cy)。
"""
import math
import logging

log = logging.getLogger("slimel.script.particle_burst")


def run(ctx):
    cfg = ctx.script_cfg.view("particle_burst")
    count = int(cfg.get("count", 24))
    speed = float(cfg.get("speed", 4.0))
    ripple = bool(cfg.get("ripple", True))

    # spread=2π 表示全方向均匀发射；base_angle 为起始角
    ctx.particles.emit(ctx.cx, ctx.cy, count, speed,
                        spread=2.0 * math.pi, base_angle=0.0)
    if ripple:
        ctx.add_ripple(ctx.cx, ctx.cy)
    log.info("粒子迸发：%d 个，速度 %.1f", count, speed)
