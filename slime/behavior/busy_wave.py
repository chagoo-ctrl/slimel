"""忙碌边缘行波（原主窗口 SlimeBall._update_busy_wave，D3 迁入 behavior）。

强度朝目标缓入缓出，相位随时间推进（帧率无关）。
相位速率 = 瓣数·2π/周期，使整圈波形恰好在 busy_wave_period 秒转完一圈。
目标强度 busy_wave_target 由 BehaviorHost.set_busy_target 写入（主窗口 set_busy
委托），形变读取见 behavior/body/path.py 的 _deform_busy_wave。
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from slime_ball import SlimeBall


def update_busy_wave(ctx: "SlimeBall") -> None:
    """推进忙碌行波一帧：强度指数缓动 + 有起伏时推进并归一化相位。"""
    cfg = ctx.cfg
    # 强度指数缓动（按 dt_scale 缩放，帧率无关）
    k = min(1.0, cfg.busy_wave_fade * ctx.dt_scale)
    ctx.busy_wave_strength += (ctx.busy_wave_target -
                               ctx.busy_wave_strength) * k
    if abs(ctx.busy_wave_target - ctx.busy_wave_strength) < 0.001:
        ctx.busy_wave_strength = float(ctx.busy_wave_target)
    # 有起伏时才推进相位（关闭时不白跑）
    if ctx.busy_wave_strength > 0.001 and cfg.busy_wave_enabled:
        lobes = max(1, int(cfg.busy_wave_lobes))
        rate = lobes * 2.0 * math.pi / max(0.05, cfg.busy_wave_period)
        ctx.busy_wave_phase += rate * ctx.dt
        # 归一化到 2π·lobe，避免长时间运行浮点增长
        ctx.busy_wave_phase %= 2.0 * math.pi * lobes
