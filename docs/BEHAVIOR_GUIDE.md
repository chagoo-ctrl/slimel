# slime.behavior 行为层开发指南

状态机编排之后的全部「主动行为」——自主控制器、膜交互、眼睛、身体形变、
弹簧与忙碌波动效、表情收口——都收编在 `slime/behavior/`（Layer2）。
`slime/shapes/` 瘦身为纯几何库（Layer1）。本指南说明包结构、分层规则、
一帧行为链的固定顺序，以及**如何在不改 `slime_ball.py` 的前提下加新行为**。

---

## 1. 包结构与职责

```
slime/
  states.py      # Layer0：8 态状态机 + 统一迁移入口（behavior 向下依赖它）
  particles.py   # Layer0：纯粒子积分/发射/绘制（不迁入 behavior）
  shapes/        # Layer1：纯几何（geometry 几何工具 / boolean 布尔并集）
  behavior/      # Layer2：行为层（本指南范围）
    __init__.py     # 统一导出（导入顺序：body → controllers/effects/eye/
                    #   springs/busy_wave/expression → host，避免循环导入）
    host.py         # BehaviorHost：统一 update 编排 + 控制器互斥
    expression.py   # 表情唯一收口（合法值兜底）
    effects.py      # 膜交互/wake/涟漪/穿膜与环境粒子（原 interaction.py）
    eye.py          # 眼睛基准平滑 + 最终钳制（原 eye.py）
    springs.py      # 膜/瞳孔弹簧平滑（原主窗口 _smooth_springs）
    busy_wave.py    # 忙碌边缘行波（原主窗口 _update_busy_wave）
    body/
      deform.py     # 9 个 _deform_* 纯形变函数（原 shapes/deform.py）
      path.py       # build_body_path 等轮廓入口 + 帧缓存 + 水滴/组合轮廓
    controllers/
      demo.py       # 演示控制器 Demo（含 SEQUENCE）
      wander.py     # 漫游控制器 WanderController
  demo.py / wander.py / interaction.py / eye.py
                 # Layer2 薄 re-export 门面，兼容旧 import 路径
```

分层方向（由 `test_architecture.py` 静态强制）：

| 层 | 模块 | 可依赖 |
|----|-------|--------|
| Layer0 | states / particles / physics / config / boundary / containers / gfx / ui … | 同层或更低，禁 QtWidgets（叶子） |
| Layer1 | shapes（仅 geometry/boolean） | Layer0 |
| Layer2 | **behavior**、lens、render、eye、interaction、demo、wander、frame_sources | Layer0/Layer1 与同层 |
| Layer3 | `slime_ball.py`（包外组合根） | 任意层，唯一允许接 `slime.script` |

关键约束：

- Layer0/Layer1 **不得反向依赖** behavior；`shapes` 不设 behavior 门面。
- behavior **禁止 import `slime.script`**；脚本 brain 一律经
  `ctx.script_mgr.update_brains(...)` 鸭子调用。
- 包内一律**相对导入**；新增函数类型注解齐全（主体注解覆盖率 ≥ 90%）。
- 依赖必须无环。

---

## 2. 相对导入层级（最易错，照此写）

```
behavior/body/*.py、behavior/controllers/*.py  → slime 顶层用三个点 ...
    from ...states import HANG, RELEASE
    from ...physics import smooth_path, angle_diff
    from ...shapes.geometry import _teardrop_geometry
    from ...shapes.boolean import _union_paths

behavior/*.py（effects/eye/springs/busy_wave/host/expression）→ 顶层用两个点 ..
    from ..states import IDLE
    from ..boundary import eye_offset_for_side

behavior 包内互引用单个点 .
    eye.py:    from .body.path import build_body_path
    host.py:   from .effects import compute_membrane
    body/path.py: from .deform import _deform_wake
```

`TYPE_CHECKING` 下的类型注解同理（如 body 内 `from ...config import SlimeConfig`）；
`from slime_ball import SlimeBall` 仅用于类型注解，是包外模块，保持绝对写法。

---

## 3. 一帧行为链：BehaviorHost.update 的固定顺序

`slime_ball.SlimeBall._tick()` 分三段：前置（时间/屏幕几何/光标/鼠标速度）→
`self.behavior.update(self, dt, gpos)` + `self.particles.update(dt_scale)` →
后置（body/edge 帧缓存、准备背景）。**行为链顺序固化在 `host.py`，逐行对齐
历史 `_tick`，任何调换都可能改变积分结果，改动后必须固定 `random.seed` 逐帧对拍。**

```
update_state(ctx, gpos)                 # 1) 状态机分发
ctx._finish_form_close_if_done()        # 2) 表单关闭收尾（鸭子调用，必须紧跟状态机）
demo.update   （仅 active）              # 3) 自主控制器（互斥）
wander.update （仅 active）
ctx.brain.update（非 None 时）           # 4) 核心 brain + 脚本 brain（鸭子调用）
ctx.script_mgr.update_brains(ctx, dt)
compute_membrane                        # 5) 膜目标 → 眼睛基准 → 弹簧 → 眼睛钳制
update_eye_base
smooth_membrane_springs
finalize_eyes
update_wake                             # 6) 尾迹 → 涟漪 → 穿膜检测 → 环境粒子
update_ripples
check_membrane_crossing
emit_interaction_particles
finalize_expression                     # 7) 表情唯一收口（所有控制器/脚本之后）
update_busy_wave                        # 8) 忙碌边缘行波
```

> `particles.update`（纯积分，Layer0）在 `behavior.update` 返回后由主窗口调用。
> 它与忙碌波读写互不相交、均不消耗随机数，先后不改变结果。
>
> 第 2 步之所以留在状态机之后：表单关闭收尾会经菜单快照**回写 `ctx.state`**，
> 若提前到状态机之前，那一帧会跑错 updater。它通过 `ctx.` 鸭子调用，菜单的
> hard_reset/close/snapshot 仍留在主窗口，behavior 不碰菜单。

### 控制器互斥（host 的方法，不占主窗口方法名额）

| BehaviorHost 方法 | 作用 | 主窗口委托点 |
|---|---|---|
| `start_demo(ctx)` | 停漫游、启演示 | `_start_demo`（菜单 hard_reset/快照留主窗口） |
| `stop_demo(ctx)` | 停演示 | — |
| `toggle_wander(ctx)` | 停演示；切换漫游开关 | `_toggle_wander`（菜单 close 留主窗口） |
| `on_user_interact(ctx)` | 点击身体即停 demo/wander | `mousePressEvent` |
| `set_busy_target(flag)` | 写忙碌波目标强度 | 主窗口 `set_busy`（方法名保留） |

---

## 4. 五类扩展点（都不需要改 slime_ball.py）

### 4.1 加新动效（每帧反馈，例如「呼吸」）

1. 在 `behavior/effects.py` 写 `update_xxx(ctx) -> None`（只读写 ctx 字段，注解齐全）；
2. 在 `behavior/host.py` 的 `BehaviorHost.update` 行为链**对应位置**插入一行调用。

两步都在 behavior 包内。位置决定它与膜/眼/粒子的先后，参考第 3 节顺序，勿随意穿插。

### 4.2 加新形变（改变轮廓，例如「尖耳」）

1. 在 `behavior/body/deform.py` 写纯函数 `_deform_xxx(x, y, a, ..., cfg)`，
   不直接读全局、只由入参返回新坐标；
2. 在 `behavior/body/path.py` 的 `build_combined_body_path` 对应阶段插入调用：
   - 基底圆阶段（径向混合）、笛卡尔变换阶段、表面波动阶段三选一，按形变性质归位。

两步都在 `behavior/body/` 内。形变顺序为直白硬编码（不做注册表遍历），
最易读、最易逐帧调试；**不要重新引入已删除的 `DEFORM_PIPELINE` 死列表。**

### 4.3 加新控制器（自主行为）

1. 在 `behavior/controllers/` 写控制器类，提供 `start(ctx)`/`stop(ctx)`/
   `update(ctx, dt)`/`active` 属性；
2. 在 `BehaviorHost.__init__` 持有它，在 `update` 行为链第 3 段纳入推进，
   并在 `start_demo/stop_demo/toggle_wander/on_user_interact` 中处理与现有
   控制器的互斥关系。

「意图型控制器」（如 demo：只写 expression/poly_*/tentacles 等意图字段）与
「物理型控制器」（如 wander：直接写 state/fly_vx/squash 并调 `ctx.move`）
定位不同，新控制器优先采用意图型。

### 4.4 加新物理状态

`states.py` 加状态常量 + `_update_xxx(ctx, gpos)` + 注册进 `STATE_UPDATERS`
（这套流程本已存在，此处仅文档化）。behavior 通过 `update_state` 自动分发，无需改 host。

### 4.5 加新表情

1. `behavior/expression.py` 的 `VALID_EXPRESSIONS` 加入新值；
2. `slime/render/layers/face.py` 增加对应绘制分支。

`finalize_expression(ctx)` 在行为链末尾兜底：非法/缺失值回退
`DEFAULT_EXPRESSION`，合法值原样透传。demo/脚本仍可直写 `ctx.expression`，
**契约不变**；未来做「状态联动表情 / 过渡动画」只改 `expression.py` 与 `face.py`，
这是表情的唯一挂点。

---

## 5. 必须留在主窗口的公共契约（behavior 经 ctx 鸭子调用）

| 名字 | 留主窗口的原因 |
|---|---|
| `add_ripple(x, y)` | 脚本 particle_burst 与鼠标事件都调；behavior 经 `ctx.add_ripple` 调 |
| `set_busy(flag)` | 方法名保留（安装流程 `_start_install/_on_install_finished` 调），方法体委托 host |
| `stick_at(...)` | states 的 DRAG/FLY 撞边回调，内含 `QWidget.move`，必须留主窗口 |
| `wander_active` | `@property` 保留；states._update_fly 用 `getattr(ctx,'wander_active')` 读 |
| `reset_kinematics` | 保留（委托 states），demo 每帧调 |
| `mouse_local_pos` | effects/eye 依赖，留主窗口 |
| 菜单 hard_reset/close/snapshot、窗口 move、particles 积分 | 分别属 UI/Qt/ Layer0，behavior 不收编 |

主窗口 `SlimeBall` 方法数有架构上限（只减不增）：委托只能改现有方法体，
**不得新起方法名**；新逻辑优先放进 behavior 包。

---

## 6. 验证方式

每完成一处改动，按顺序自检：

```bash
QT_QPA_PLATFORM=offscreen bash run_tests.sh   # 全部回归须绿（含架构护栏）
python test_architecture.py                   # 17 项静态护栏须全绿
```

- grep 确认无旧路径残留（如 `slime.shapes.deform/path`、已删除的主窗口方法名）。
- 凡是改动行为链顺序 / 控制器 / 动效的，固定 `random.seed` 后逐帧对拍
  （wander/effects/particles 发射都用 `random`），物理量、身体路径、粒子逐帧一致才算过。

---

## 7. 已知技术债（本次只记录，不在行为层重构中处理）

1. **wander 越界写物理**：直接写 `state=FLY/fly_vx/squash/stick_nx/ny` 并调
   `ctx.move`，与 demo「只写意图」不同。区分「意图型(demo)/物理型(wander)」，暂不重构。
2. **random 非确定性**：wander/effects/particles 用全局 `random`，对拍时必须固定 seed。
3. **RELEASE 封存状态**：有 updater 无入口，搬迁/重构时不得顺手启用。
4. **test_wander.py 是大杂烩**（wander/form_view/busy_wave/lens/config）：
   目前靠薄门面保持绿，未来可拆 `test_behavior.py`。
