# 像素水球悬浮球 · 开发文档

PySide6 透明置顶悬浮窗：像素风天蓝色发光水球，弹性膜交互、长按悬挂水滴、甩出撞边粘墙、松手下坠弹跳、右键本体变形菜单、Liquid Glass 折射与光标倒影。

本文档记录架构、坐标系统、模块依赖、ctx 属性契约、状态机、渲染管线、配置注册表规则、文件联动规则、命名约定与扩展方式，让第一次接触本项目的人也能快速上手并安全修改。

---

## 1. 运行

```bash
# 必须在 slimel/ 目录下运行（代码用 from slime import ... 绝对包导入）
pip install PySide6 numpy   # PySide6 必须用官方源 -i https://pypi.org/simple/，清华源没有
python slime_ball.py
```

- 依赖：**PySide6 + numpy**（lens.py / renderer.py 用 numpy 向量化，PySide6 不会自动装 numpy）。
- Python ≥ 3.10（开发环境 3.14；`np.interp(period=...)` 需 numpy ≥ 1.16）。
- **左键短按拖动**；**长按 0.35s** 进入水滴悬挂（质心下垂+惯性晃动）。
- 悬挂时松手：鼠标速度超阈值 → **甩出**（FLY，撞边粘墙）；低速 → **下坠弹跳**（FALL，重力下落 1.6R→撞虚拟地面压扁→弹两下→静止）。
- 粘墙后左键撕下（有撕下保护，远离边缘才允许重新吸附）。
- **右键打开菜单**（本体变形为圆角矩形面板，当前含「退出」项；右键关闭，点击菜单形状外的透明区域穿透到下层窗口）。
- 窗口 1300×1300 透明，球半径 36 屏幕像素，PIXEL=2（内部 650×650 低分辨率画布最近邻放大）。

---

## 2. 目录结构

```
slime_ball.py            主窗口 QWidget：窗口标志/鼠标事件/主循环编排
slime/
├── __init__.py          导出 SlimeConfig / SettingSpec / SETTINGS / 查询接口
├── config.py            SlimeConfig dataclass + SettingSpec 元数据注册表
├── physics.py           无 QWidget 依赖的数学/几何工具：spring / angle_diff / lerp_angle / clamp / smooth_path
├── boundary.py          ScreenBoundary：屏幕圆角矩形约束（纯几何，可单测）
├── particles.py         ParticleSystem：发射/更新/绘制
├── shapes.py            身体轮廓构造 + 倒影几何工具（射线求交/曲率估计）
├── renderer.py          SlimeRenderer：辉光/身体/折射/玻璃光/高光/倒影/涟漪/眼睛
├── interaction.py       膜交互：出入迟滞/凹陷顶出/wake/眼睛基准与钳制/涟漪/粒子
├── capture.py           ScreenCapture：降频抓屏（affinity/opacity），供真背景折射/录屏
├── lens.py              球面透镜扭曲（numpy 径向重映射，按实时轮廓适配形状）
├── cursor_capture.py    Windows 系统光标图案抓取（GetIconInfo 原生位图 + 句柄缓存）
├── menu.py              SlimeMenu：菜单项/布局/命中/动画/文字/屏幕边缘避让
├── states.py            状态常量 + 每状态 update 函数 + STATE_UPDATERS 分发表
├── demo.py              脚本化演示控制器（表情/触手/多边形序列自动播放）
└── wander.py            自主漫游控制器（IDLE→FLY→STICK 循环 + 动效意图）
```

主窗口只做编排，所有逻辑在包内；模块通过鸭子类型访问 `ctx`（即 SlimeBall 实例）的属性。

---

## 3. 模块依赖层级（必须遵守）

依赖只能从上到下，**禁止反向依赖，禁止同层循环 import**：

```
Layer 0（叶子，零内部依赖）:
  config.py        ← 所有人都可以 import
  physics.py
  boundary.py
  particles.py
  states.py        ← 只定义常量和 update 函数，不 import 任何内部模块
  menu.py          ← 不 import 任何内部模块（保持独立）
  capture.py
  cursor_capture.py

Layer 1（依赖 Layer 0）:
  shapes.py        → physics, states

Layer 2（依赖 Layer 0-1）:
  lens.py          → shapes
  interaction.py   → physics, states, shapes（函数内 lazy import）
  renderer.py      → states, shapes, lens（方法内 lazy import）
  demo.py          → states（脚本化演示控制器，写意图字段）
  wander.py        → states, physics（漫游控制器：IDLE→FLY→STICK 循环 + 动效意图）

Layer 3（编排层，唯一 import 所有模块的文件）:
  slime_ball.py    → 全部
```

### 3.1 依赖规则

1. **包内任何模块不许 import slime_ball**（会循环）。需要主窗口能力时通过 `ctx` 参数访问。
2. **states.py 不 import shapes/renderer/interaction**。状态函数只读写 ctx 上的物理字段，不构造几何、不绘制。states.py 唯一使用的主窗口方法是 `ctx._spring()`（见 §11.2）和 `ctx.stick_at()`。
3. **menu.py 不 import 任何内部模块**。它通过 ctx 读状态、通过 cfg 读参数，自己管布局和文字绘制。
4. **interaction.py 可在顶层 import shapes**（shapes 不反向依赖 interaction，无循环风险；v0.1.8 起从函数内 lazy import 提升到模块级以消除每帧函数调用开销）。renderer.py 可在顶层 import states/shapes/lens（均不反向依赖 renderer）。以后新增跨层引用遵循同样原则：被引用方不反向依赖时可顶层 import，否则 lazy。
5. **shapes.py 不许 import renderer/interaction/menu**。形状模块只管几何，不管视觉和交互。
6. **新增模块时先确定它在哪一层**，只能依赖比它低的层。

---

## 4. 主循环数据流（_tick + paintEvent，约 16ms/帧）

物理更新在 `_tick()` 中、渲染在 `paintEvent` 中，二者解耦：
- QTimer 触发 `_frame()`：计算 `dt`/`dt_scale` → 调 `_tick()` 推进物理 → `update()` 请求重绘。窗口被遮挡/最小化时 QTimer 仍驱动物理，恢复显示时球不会卡在旧位置。
- `paintEvent` 只做渲染；若在无 timer tick 时被触发（系统重绘/`grab()`/首帧），用固定 `REF_DT`(1/60s) 补一帧 `_tick()`，保证每次重绘恰好一步物理（测试确定性）。

`_tick()` 步骤：

1. 建内部低分辨率 QPixmap（IW×IH，关抗锯齿）
2. 记录 `dt`（真实帧间隔，上限 max_dt 防卡顿后跳变）
3. `_fetch_cursor_pixmap(now)`：降频抓取系统光标图案（句柄缓存，光标没变就零开销）
4. `_update_mouse_velocity(gpos)`：指数平滑全局鼠标速度（归一化到 60fps 等效像素/帧）
5. `states.update_state(ctx, gpos)`：DRAG 转换检查 + 分发给当前状态
6. `demo.update(ctx, dt)`（若 active）：脚本化演示，写意图字段（expression/poly/tentacles）
7. `brain.update(ctx, dt)`：行为树钩子（默认 None，零开销）
8. `interaction.compute_membrane(ctx)`：算膜变形/瞳孔目标 `_t*`（IDLE/DRAG/MENU 三态有膜交互）
9. `interaction.update_eye_base(ctx)`：平滑眼睛基准位置+旋转
10. `_smooth_springs()`：px/py 弹簧 → **finalize_eyes（眼睛最终位置+钳制）** → deform 弹簧 → deform_angle 插值
11. `update_wake / update_ripples / check_membrane_crossing / emit_interaction_particles`
12. `particles.update(dt_scale)`
13. `begin_body_path_cache / begin_edge_table_cache`：物理完成后缓存本帧 body path 和边缘表
14. `_prepare_background()`：从 ScreenCapture 缓存裁剪球后屏幕区域 → lens.distort 透镜扭曲
`paintEvent()` 渲染顺序（内部画布）：glow → bg_refraction(若有帧) → body(平涂+渐变) → refraction → glass_edge → specular → cursor_mirror → ripples → particles → eyes；渲染结束 `end_body_path_cache / end_edge_table_cache` 释放缓存。
15. 内部画布 `Qt.FastTransformation` 放大到窗口
16. 屏幕分辨率 painter 叠加菜单文字（抗锯齿），blit 到屏幕

### 4.1 眼睛管线的调用顺序（重要）

`finalize_eyes` 在 `_smooth_springs` 内部调用，夹在 px/py 弹簧之后、deform 弹簧之前。这意味着眼睛钳制使用**本帧的 px/py**但**上一帧的 deform**（1 帧滞后，视觉不可察）。如果以后调整弹簧顺序，必须保证 finalize_eyes 在所有影响 body path 的弹簧之后调用，否则眼睛可能钳制在过时的轮廓上。

---

## 5. 坐标系与单位（极易踩坑，必读）

项目里同时存在三套坐标和两套物理单位，改代码前必须搞清楚：

### 5.1 三套坐标

| 坐标系 | 用途 | 换算 |
|--------|------|------|
| **屏幕像素** | 窗口 move、鼠标全局位置、FLY 速度、FALL 重力/速度、boundary 检测 | 物理像素 |
| **内部像素** | 所有绘制、几何轮廓、弹簧物理、HANG 质心、粒子位置 | 内部 = 屏幕 ÷ `S`（S=pixel_scale=2） |
| **归一化** | 膜出入判定（nd<1）、变形 profile、透镜 t=d/edge_d | 归一化 = 内部 ÷ R |

- 球心内部坐标 `(cx, cy)` = `(IW/2, IH/2)` = `(325, 325)`；R=18 内部 = 36 屏幕。
- 球心屏幕坐标 = `(x() + cx*S, y() + cy*S)`。

### 5.2 config 字段的坐标约定

- 字段名带 **`_screen` 后缀**的是屏幕像素值，分两类换算：
  - **A 类（几何量程）**：在 `_init_geometry()` 里除以 S 一次性换算成内部值存到 ctx 字段（如 `max_bump_screen` → `ctx.max_bump`、`press_range_screen` → `ctx.press_range`、`pupil_max_screen` → `ctx.pupil_max` 等）。
  - **B 类（绘制/布局尺寸）**：在消费模块中使用时 `/S`（如 `eye_dx_screen`、`eye_r_screen`、`menu_*_screen`、`ripple_grow_screen`），因为它们在 morph/绘制时动态使用，不缓存到 ctx。
  - 新增 `_screen` 字段时必须明确属于 A 类还是 B 类；A 类必须在 `_init_geometry()` 中换算，B 类在使用处 `/S`。
- **不带后缀**的字段直接是内部坐标值或无量纲系数（如 `gravity`、`eye_stick_offset`、`bump_cap`）。
- 颜色字段是 `(r, g, b)` 元组，renderer 用时转 QColor。

### 5.3 物理单位

- **大多数弹簧/重力是内部坐标、按 16ms/帧调参**（如 gravity=2.86、mem_k=0.18）。这些系数**不乘 dt**，改帧率会影响手感。
- **FALL 状态的 fall_gravity=0.8 是屏幕像素/帧²**（加速度），**fall_vy 是屏幕像素/帧**（速度），因为 FALL 直接 move 窗口。注意和悬挂重力的单位区别。
- **FLY 的 fly_vx/vy 也是屏幕像素/帧**。
- **鼠标速度 mouse_vx/vy 是屏幕像素/帧**，在 HANG 里除以 S 转内部后使用。

### 5.4 角度单位（陷阱！）

- 全项目**几乎所有角度用弧度**（math.atan2、math.cos/sin、deform_angle、stretch_dir、wake_angle）。
- **唯独眼睛旋转 `_eye_rot` 用度**（STICK 的 90°/-90°/135° 等）。
- `update_eye_base` 里角度 lerp 用度，`finalize_eyes` 里 `math.radians(ctx._eye_rot)` 转弧度。
- 加新角度相关代码时先确认单位，不要混用。

---

## 6. ctx 属性契约（SlimeBall 实例字段）

所有模块通过 `ctx.xxx` 鸭子类型访问主窗口。下表按子系统分组，标注每个字段的**写入者**和**读取者**。渲染层（renderer）原则上**只读不写**物理状态。

### 6.1 几何（_init_geometry 初始化，改半径后需重建）

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `S` | pixel_scale | _init_geometry | 全部 |
| `IW, IH` | 内部画布尺寸 | _init_geometry | renderer, slime_ball |
| `cx, cy` | 球心内部坐标（窗口中心） | _init_geometry | 全部 |
| `R` | 球半径（内部） | _init_geometry | 全部 |
| `body_cx, body_cy` | 身体质心内部坐标（HANG 时≠cx,cy） | states | shapes, renderer, interaction, lens |
| `press_range, max_dent, max_bump` | 膜交互量程（内部） | _init_geometry | interaction, renderer |
| `pupil_max, pupil_dist, wake_cap` | 瞳孔/尾迹量程（内部） | _init_geometry | interaction |

### 6.2 状态

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `state` | 当前状态常量 | states, slime_ball鼠标事件, menu(关闭恢复) | 全部 |
| `_prev_state` | 开菜单前的状态 | slime_ball | menu |
| `_menu_snapshot` | 开菜单时的状态快照 dict | slime_ball | states, menu, interaction |
| `dragging` | 左键按住中 | slime_ball | states |
| `press_time` | 按下时刻 | slime_ball | states |
| `stick_grace` | 撕下保护中 | slime_ball, states | states |
| `mouse_vx, mouse_vy` | 指数平滑鼠标速度（屏幕像素/帧） | _update_mouse_velocity | states(HANG 冲量), interaction(HANG 瞳孔), slime_ball(FLY 阈值) |
| `prev_gpos` | 上一帧鼠标全局位置 | _update_mouse_velocity | _update_mouse_velocity |
| `drag_offset` | DRAG 时鼠标与窗口左上角偏移 | slime_ball | slime_ball |

### 6.3 膜/瞳孔弹簧（_t 前缀=目标值）

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `px, py` | 瞳孔当前位移（内部） | _smooth_springs | finalize_eyes |
| `px_v, py_v` | 瞳孔速度 | _smooth_springs | _smooth_springs |
| `deform` | 膜变形量（正=凸起，负=凹陷） | _smooth_springs | shapes, renderer, interaction |
| `deform_v` | 膜变形速度 | _smooth_springs | _smooth_springs |
| `deform_angle` | 膜变形方向（弧度） | _smooth_springs | shapes, interaction |
| `_tpx, _tpy` | 瞳孔目标位移 | compute_membrane | _smooth_springs |
| `_tdeform` | 膜变形目标量 | compute_membrane | _smooth_springs |
| `_tangle` | 膜变形目标方向 | compute_membrane | _smooth_springs |

### 6.4 眼睛（_eye_ 前缀）

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `_eye_bx, _eye_by` | 眼睛基准位置（平滑后） | update_eye_base | finalize_eyes |
| `_eye_rot` | 眼睛旋转（**度**） | update_eye_base | finalize_eyes |
| `_eye_lx, _ly` | 左眼最终位置 | finalize_eyes | renderer |
| `_eye_rx, _ry` | 右眼最终位置 | finalize_eyes | renderer |

规则：`update_eye_base` 只算基准位置/旋转；`finalize_eyes` 算最终位置（基准+旋转+瞳孔）并逐眼钳制；renderer 只读 `_eye_lx/ly/rx/ry` 绘制，不做任何位置计算。

### 6.5 悬挂/水滴（HANG/RELEASE/FALL）

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `bx, by` | 水滴质心内部坐标 | states(HANG), slime_ball(松手) | shapes, interaction |
| `bx_v, by_v` | 质心速度 | states | states |
| `ax, ay` | 尖端锚点内部坐标 | states, slime_ball | shapes |
| `ax_v, ay_v` | 尖端速度 | states | states |

### 6.6 飞行（FLY）

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `fly_vx, fly_vy` | 飞行速度（屏幕像素/帧） | slime_ball, states | states |
| `stretch_amt` | 拉长量 0~1 | states | shapes |
| `stretch_dir` | 拉长方向（弧度） | states | shapes, interaction |

### 6.7 下坠（FALL）

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `fall_vy` | 下坠速度（屏幕像素/帧） | slime_ball(松手清零), states | states, interaction |
| `fall_ground_y` | 虚拟地面屏幕 y 坐标 | slime_ball | states |

### 6.8 粘墙（STICK）

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `stick_side` | left/right/top/bottom/tl/tr/bl/br | stick_at, menu | shapes, interaction, menu |
| `stick_nx, stick_ny` | 指向屏幕外的单位法线 | stick_at, menu, slime_ball(FALL 时设 0,1) | shapes |
| `squash, squash_v` | 压扁量和速度 | states, slime_ball, menu | shapes, states, renderer |

### 6.9 膜交互状态

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `_inside` | 指针当前是否在膜内 | compute_membrane | check_membrane_crossing |
| `_prev_inside` | 上一帧是否在膜内（迟滞） | check_membrane_crossing | compute_membrane |
| `wake_x, wake_y` | 尾迹平滑位移（仅 update_wake 内部用） | update_wake | update_wake |
| `wake_amt` | 尾迹幅度 | update_wake | shapes |
| `wake_angle` | 尾迹方向（弧度） | update_wake | shapes |
| `prev_im` | 上一帧鼠标内部位置 | update_wake | update_wake |
| `_first` | update_wake 首帧标志（避免首帧跳变） | slime_ball(初始化), interaction | interaction |
| `ripples` | 涟漪列表 `[x,y,r,alpha]` | add_ripple, update_ripples | renderer, update_ripples |

### 6.10 缓存（每帧刷新，renderer 只读）

| 字段 | 含义 | 写 | 读 |
|------|------|----|----|
| `_bg_pix` | 透镜扭曲后的背景 QImage | _prepare_background | renderer |
| `_bg_ox, _bg_oy` | 背景图左上角内部坐标 | _prepare_background | renderer |
| `_cursor_pm` | 系统光标 QPixmap | _fetch_cursor_pixmap | renderer |
| `_cursor_hs` | 光标热点 (x,y) | _fetch_cursor_pixmap | renderer |
| `_cursor_pos` | 当前鼠标全局位置 | paintEvent | menu, renderer |

### 6.11 子系统实例

| 字段 | 类型 | 用途 |
|------|------|------|
| `cfg` | SlimeConfig | 所有参数 |
| `boundary` | ScreenBoundary | 屏幕边缘约束 |
| `particles` | ParticleSystem | 粒子 |
| `renderer` | SlimeRenderer | 绘制 |
| `capture` | ScreenCapture | 抓屏 |
| `menu` | SlimeMenu | 菜单 |
| `brain` | Brain/None | 行为树钩子（默认 None） |
| `screen_geo` | QRect | 主屏幕 availableGeometry |

### 6.12 意图字段（brain/demo 写入，渲染/形状读取）

- `expression`：表情字符串，控制 `draw_eyes` 的眼睛形状。已实现：`'normal'`（实心椭圆，默认）、`'squeeze'`（`><` 眯眼）、`'hollow'`（空心椭圆环）；常量在 `renderer.py`（`EXPR_NORMAL/SQUEEZE/HOLLOW`）。加新表情见 §13.2，未识别值按 normal 处理。
- `poly_sides`：int，主体多边形边数（0=圆，3/4/5/6=正多边形）。`build_circle_path` 按此在圆与多边形间径向插值。
- `poly_morph`：float 0~1，多边形变形混合度（0=纯圆，1=纯多边形）。
- `tentacles`：list[dict]，触手参数列表。每项含 `base_angle`（锚点方向弧度）, `tip_dist`（锚点到圆心距离，内部像素）, `tip_hw`（平顶半宽，内部像素）, `growth`（0~1 伸出进度）。`build_combined_body_path` 将每个 growth>0 的触手生成纯梯形路径，与基底轮廓通过 QPainterPath.united() 布尔并集，生成单一闭合路径（§17.4.5）。方向绕圆心像秒针旋转。
- `desired_vx, desired_vy`：自主移动期望速度，未来 WANDER 状态读取
- `wander_shape`：float 0~1，漫游台型变形量（平滑后），`shapes.build_circle_path` 读取（DEV §17.7.1）
- `wander_dir_x, wander_dir_y`：float，漫游平滑前进方向单位向量，`shapes.build_circle_path` 读取
- `wander_waves`：list[float]，漫游边缘行波相位列表（0=前方，1=后方），`shapes.build_circle_path` 读取

---

## 7. 配置系统（config.py）

所有可调参数集中在 `SlimeConfig` dataclass，每项有唯一编号和 `SettingSpec` 元数据。**详细参数清单直接看 config.py 的字段注释（每个字段都带编号）**，本节只讲规则。

### 7.1 编号规则

| 编号段 | 分类 | 编号段 | 分类 |
|--------|------|--------|------|
| 1xxx | 窗口/渲染 | 7xxx | 辉光/玻璃 |
| 2xxx | 物理弹簧 | 8xxx | 透镜/倒影/抓屏 |
| 3xxx | 膜交互 | 9xxx | 菜单 |
| 4xxx | 状态阈值 | 10xxx | 颜色 |
| 5xxx | 眼睛 | 11xxx | 形状/几何 |
| 6xxx | 粒子/涟漪 | 12xxx | 内部固定 |

### 7.2 新增配置项的强制步骤

1. **在 `SlimeConfig` 加字段**，带编号注释和默认值，放在正确的分类段内。
2. **在 `SETTINGS` 元组加对应的 `SettingSpec`**。两步缺一不可——少了 Spec 则设置菜单看不到，少了字段则 Spec 引用不存在的 key。
3. **在消费模块中通过 `ctx.cfg.xxx` 访问**，不许在模块里写硬编码魔法数字。
4. 如果参数只在特定条件下有意义（如抓帧间隔只在抓屏开启时），传 `visible_if=lambda cfg: cfg.some_flag != 'off'`。
5. 如果是屏幕像素参数，字段名加 `_screen` 后缀，并在 `_init_geometry()` 里换算。

### 7.3 编号铁律

- **编号一旦发布永不复用、永不重排**。未来存档/配置文件可能按 ID 引用，删参数就留空号。
- 已知空号：**7001**（早期辉光参数，已删除）。dataclass 字段顺序应与编号顺序一致（如 6028 应排在 6027 之后，不要插在中段）。
- 删除参数时：从 SETTINGS 删 Spec，dataclass 字段可保留（防旧存档崩溃）或同步删除（v0.x 阶段无存档兼容负担时可删）。
- 新增分类需要新开一个 xxxx 号段，不能塞进现有段。

### 7.4 editable=False 的判定标准

以下参数标记为 `editable=False`（不在设置菜单暴露）：
- 改了会导致渲染崩溃或几何越界（迭代次数、射线距离、轮廓指数）
- 纯内部阈值（morph_threshold、stretch_threshold 等）
- 粒子数量/速度等微调对用户无意义的参数
- 代码逻辑依赖的固定状态值（release_done、stick_impact_squash）

### 7.5 SettingSpec 字段

- `id`：唯一编号
- `key`：SlimeConfig 字段名（必须与 dataclass 字段名完全一致）
- `label`：设置菜单显示名
- `category`：分类常量（CAT_RENDER 等）
- `editable`：False = 固定参数
- `vtype`：`"float"` / `"int"` / `"color"` / `"str"` / `"bool"`
- `vmin/vmax/step`：滑块范围和步长
- `visible_if(cfg) -> bool`：条件显示（只控制 UI 显隐，不影响运行时值）
- `desc`：说明文字

### 7.6 查询接口

```python
from slime import SETTINGS, get_editable_settings, get_setting_by_id, get_settings_by_category

get_editable_settings(cfg)          # 所有 editable=True 且 visible_if 通过的设置
get_setting_by_id(8009)             # 按编号查 SettingSpec
get_settings_by_category("物理")     # 按分类查
```

### 7.7 颜色约定

- config 中颜色用 `(r, g, b)` 元组（vtype="color"），renderer 里 `QColor(r, g, b, alpha)`。
- 渐变色标（glow_stops/body_stops）用 `(pos, r, g, b, alpha)` 元组。
- 多数颜色字段是 `(r,g,b)` 元组；**particle_colors 是 QColor 元组**，editable=False，不经过 color picker。
- **eye_color 是 QColor 但 editable=True**（SettingSpec 10002）：设置 UI 读写时必须做 QColor↔`(r,g,b,a)` 元组转换，不能直接 setattr 元组。存档同理（见 §13.3）。新增 editable 的颜色字段建议统一用 `(r,g,b,a)` 元组而非 QColor，避免特殊处理。

---

## 8. 状态机（slime/states.py）

| 状态 | 说明 | 转移 |
|------|------|------|
| IDLE | 静止，膜交互生效 | 按下→DRAG |
| DRAG | 短按拖动，窗口跟鼠标 | 长按≥hang_ms→HANG；碰边→STICK；松开→IDLE |
| HANG | 水滴挂在指针上，质心弹簧下垂+惯性晃 | 松开：速度>fly_threshold→FLY，否则→FALL |
| FALL | 重力下坠+尖端收回+撞虚拟地面压扁弹跳 | 弹速<fall_stop_speed→IDLE；按下→DRAG |
| FLY | 飞行，速度阻尼+拉长+拖尾粒子 | 碰边→STICK；速度<fly_stop_spd→IDLE |
| STICK | 粘墙压扁，眼睛偏移旋转，可撕下 | 按下拖动→DRAG（stick_grace=True） |
| RELEASE | 尖端弹簧收回（**预留状态，当前无入口**；HANG 松手直接进 FLY/FALL，两者各自包含尖端收回逻辑。release_done=2.0 内部像素≈0.1R，updater 已实现且可正常播放，保留供未来启用；配置项 2012-2014 编号永不复用） | 尖端距圆心<release_done→IDLE |
| MENU | 菜单打开，本体变形为圆角矩形 | 关闭动画结束→_menu_snapshot 中的状态 |

### 8.1 状态转换归属（重要）

只有两处可以改 `ctx.state`：
1. **states.py**：状态机内部转换（HANG→FLY/FALL、FLY→STICK/IDLE、FALL→IDLE 等）
2. **slime_ball.py 鼠标事件**：外部入口（按下→DRAG、右键→MENU、松手→HANG/FLY/FALL/IDLE）

**例外**：menu.py 在关闭动画结束时从 `_menu_snapshot` 恢复 state（这是快照恢复，不是新转换）。

interaction.py、shapes.py、renderer.py **不许改 ctx.state**。

**右键菜单的状态限制**：
- **DRAG、HANG 中右键被忽略**（不弹菜单，避免拖动/悬挂中误触）。
- **IDLE、STICK、FLY、FALL、RELEASE 中右键可开菜单**。FLY/FALL 开菜单时物理暂停（`_update_menu` 不更新飞行/下坠速度），`fly_vx/vy`、`fall_vy` 冻结但不快照，关闭后以冻结速度继续。若不希望此行为，应在 mousePressEvent 中把 FLY/FALL 也加入禁止开菜单的列表。
- MENU 中右键关闭菜单。

### 8.2 撕下保护

STICK→DRAG 时 `stick_grace=True`，球心距四边均>stick_grace_dist 才清除（用 `screen_geo.height()` 检测底边，不是 fall_ground_y）。避免撕下瞬间立刻粘回。

### 8.3 DRAG 边缘吸附

拖动时每帧用 `boundary.constrain(球心屏幕坐标)` 检测，命中即 `stick_at`。

### 8.4 FALL 物理细节

- 进入时窗口平移到质心（圆身留在原位不跳），尖端锚点 `ax=2cx-bx, ay=2cy-by`，然后尖端用 release/fall_tip 弹簧收回，同时整体受 fall_gravity 下坠。
- 撞底：球心屏幕 y ≥ fall_ground_y（松手质心下方 fall_drop_dist×R，默认 1.6R）时，先记录撞底前速度 impact_v=|fall_vy|，再速度反向×fall_bounce，压扁量 = min(1, impact_v/fall_squash_vref)，溅出粒子。注意压扁量必须用反弹前速度，否则会偏小 fall_bounce 倍。
- 压扁沿竖直方向（stick_nx=0, stick_ny=1），水平展开（复用 squash_compress/expand）。
- 尖端弹簧用过阻尼（fall_tip_k=0.10, fall_tip_d=1.0；临界阻尼 d≈0.63，取 1.0 保证不超调不翻转），squash 钳位 ≥0 防过冲。

### 8.5 MENU 快照

开菜单时存 `_menu_snapshot`（7 个字段：state/stick_side/stick_nx/stick_ny/squash/squash_v/stretch_amt）。关闭过程中 squash/stretch 向快照值平滑插值，眼睛目标从菜单位置插值到快照状态位置。完全关闭时一次性恢复快照。加新状态如果有需要保留的视觉形变，必须往 snapshot 里加字段。

---

## 9. 关键设计决策（别改坏了）

### 9.1 水滴/提起形状（切线+平顶+超椭圆圆角）

`shapes.build_teardrop_path`：质心 B(body_cx,body_cy)、锚点 A(ax,ay)。
**平顶模式**（`teardrop_tip_width_screen>0`，默认 8px）：A 处是一条垂直于悬挂方向的线段（台型+圆，§17.4.4）：
- 线段半宽 w = `teardrop_tip_width_screen / S × tw`，tw 为 smoothstep（tip∈[R, 1.35R] 时从 0 平滑到 1）。
- 两端点 A_left=A+w·v、A_right=A−w·v 分别对圆作外切线（`_outer_tangent`，取离另一端点较远的切点）。
- 轮廓 = 远侧圆弧 + 切线段 + A_left 超椭圆圆角 + 平顶线段 + A_right 超椭圆圆角 + 切线段。
- 圆角大小 s = w×`teardrop_corner_ratio`(0.5)，幂次 `teardrop_corner_n`(2=圆弧)。
- w≤0.01 时退化为尖顶：从 A 直接作两条切线。

**切线角修正**：`α = acos(R/tip)`（不是 asin——asin 给出的切点不与半径垂直，是历史 bug）。
acos 在 tip=R 时自然给出 α=0，因此不再需要对 α 乘 smoothstep；smoothstep 仅用于缩放平顶宽度 w。
- tip<R 直接返回圆（锥形完全收回，避免内部白线）。
- **松手不瞬移**：mouseReleaseEvent 里先 move 窗口使中心对准质心屏幕坐标，尖端锚点 `ax=2cx-bx, ay=2cy-by`（原指针处关于新圆心的镜像），再进 FALL/FLY。

### 9.2 屏幕圆角矩形边界（boundary.py）

- 四条直边**完全贴合屏幕边缘**（球心在 x=0/y=0，球一半嵌入屏外）。
- 四角圆角半径 = R，圆角圆心在 (R,R)、(gw-R,R) 等位置，保证圆弧在连接点与直边切线、法线连续。
- 球心沿圆弧滑动，最深入角点时约在 (0.29R, 0.29R)。
- `constrain()` 返回 `Hit(x,y,nx,ny,side)` 或 None；side 含 left/right/top/bottom/tl/tr/bl/br。
- FLY 高速撞边时一帧内 clamp 到边界，球心坐标始终 ≥0，不会飞出屏幕。

### 9.3 压扁变形（STICK + FALL 共用）

`shapes.build_circle_path` 里沿 stick_nx/stick_ny 外法线方向压缩 squash_compress(0.45)，垂直方向拉伸 squash_expand(0.35)，支持直边、四角对角线方向和 FALL 撞底竖直方向。

### 9.4 眼睛系统（interaction.py + renderer.py）

分三层：
1. **基准位置/旋转**（`update_eye_base`）：按状态算目标并 lerp 平滑。各状态目标由 `_eye_target_for_state()` 统一计算。
2. **最终位置与逐眼钳制**（`finalize_eyes`，在弹簧平滑后调用）：左右眼独立计算（基准 ± eye_dx 旋转后 + 瞳孔偏移），逐眼用 `_clamp_point_in_path()` 钳制，margin = max(eye_r, eye_r_y)（椭圆长轴一半）。
3. **绘制**（`renderer.draw_eyes`）：只读 `_eye_lx/ly/rx/ry`，按 `ctx.expression` 分发形状（见下）。

STICK 方向表（顺时针正）：left(右,90°) right(左,-90°) top(下,180°) bottom(上,0°) tl(右下,135°) tr(左下,-135°) br(左上,-45°) bl(右上,45°)。
- **注意**：`_eye_rot` 只旋转左右眼的**连线位置**（±eye_dx 矢量），`draw_eyes` 画的眼睛形状本身始终轴对齐、不旋转。因 eye_r=4、eye_r_y=4.4 接近圆形，视觉差异可忽略；若未来眼睛改得更细长，需在 draw_eyes 中加 painter.rotate()。
- **表情形状**（`ctx.expression`，常量在 renderer.py：`EXPR_NORMAL/SQUEEZE/HOLLOW`）：
  - `normal`：实心椭圆（默认，`_draw_eye_normal`）。
  - `squeeze`：`><` 眯眼（`_draw_eye_squeeze`）：每只眼两条粗线段在鼻侧汇合成尖，左眼 `<` 右眼 `>`；笔画宽 = `eye_r × eye_squeeze_stroke_ratio`（5015），RoundCap/RoundJoin。
  - `hollow`：空心椭圆环（`_draw_eye_hollow`）：外椭圆挖去内椭圆（内轴 = 外轴 × `eye_hollow_ratio`，5016，默认 2/3），OddEvenFill 成环，内孔透明露出身体/折射。
  - 所有表情共用同一套位置/钳制逻辑，只改形状；未识别值按 normal 处理。

### 9.5 膜出入迟滞

入膜归一化距离 nd<enter_ratio(0.9)，出膜 nd>exit_ratio(1.1)，用 `_prev_inside` 做迟滞。穿入/穿出瞬间发粒子+涟漪。MENU 状态用圆角矩形归一化距离（`_shape_normalized_dist`），圆形/圆角矩形通用。

### 9.6 像素风

内部低分辨率画布（IW=win/S=650）绘制，`Qt.FastTransformation` 最近邻放大；全程 `Antialiasing=False`，粒子用 `drawRect` 画方块。
**例外**：鼠标镜像倒影和菜单文字用 `SmoothTransformation`/`Antialiasing`（倒影柔化模拟水折射，文字保证可读）。

### 9.7 build_body_path 是形状唯一真相源

- 所有视觉层（glow/body/refraction/glass/specular/mirror/eyes 钳制/lens 边缘表）都调 `build_body_path(ctx)` 获取当前轮廓。
- **不许在 renderer 或其他地方自己拼轮廓**。
- lens._edge_table 也调它，形状变了透镜自动适配。
- build_body_path 根据 state 分发到 build_teardrop_path（HANG/RELEASE/FALL）或 build_circle_path（其余，含 MENU 圆角矩形插值）。MENU 形状用 `_rounded_rect_edge`（矩形+超椭圆圆角，§17.4.3）按射线求交，不再用 Lamé 超椭圆。
- **多边形身体**：`build_circle_path` 读 `ctx.poly_sides`（≥3）和 `ctx.poly_morph`（0~1），用 `_polygon_edge_radii` 建角度→半径查找表（正多边形+超椭圆圆角），逐顶点在圆半径与多边形半径间径向插值。偶数边多边形旋转 π/sides 使顶边水平。
- **触手**：`build_circle_path` 在生成圆形点列后调 `_insert_tentacle_caps`，对每个 growth>0 的触手计算梯形帽（`_tentacle_cap_points`，复用 `_teardrop_geometry`）。**v0.1.9.1 起回退到逐个插入帽点列方案**（v0.1.8 方案，经双触手修复）：
  1. 收集所有触手的 (a_right, a_left, cap_pts)，按 a_right 排序
  2. 遍历圆形采样点，跳过落在触手近侧弧内的点，在触手起始角度插入帽点列
  3. 帽点列顺序：T_right → 切线等距点 → 圆角+平顶+圆角 → 切线等距点 → T_left
  4. 最终点列 → `smooth_path()` → 单一闭合 QPainterPath

  **双触手重叠修复（v0.1.9.1）**：当相邻触手近侧弧重叠时，左触手左切线与右触手右切线在圆外交叉。原逻辑两帽点列间直接连接形成圆内弦，导致「切线交叉点+两切点+圆弧」围成的三角区被排除。修复：`_ray_intersection()` 计算两切线交叉点 P，左帽末尾添加 T_left→P 等距点，右帽开头添加 P→T_right 等距点，沿切线外包络连接，三角区被包含。base_angle 像秒针绕圆心旋转。

### 9.8 形状感知渐变（_shape_gradient）

辉光和身体填充共用 `SlimeRenderer._shape_gradient()`：沿 body path 采样边缘点建角度→边缘距离查找表，逐像素按 d=dist/edge_d 映射色标。圆形/圆角矩形/水滴/压扁全部自动适配，无状态分支。以后加新的渐变视觉层也用这个方法，不要另写径向渐变。

### 9.9 身体填充方案（不再改）

两层叠加：①单色平涂 body_fill_color/body_fill_alpha=50；②形状感知渐变（body_stops，中心亮边缘透）。所有状态统一，无状态分支。

### 9.10 Liquid Glass 边缘光与镜面高光

- `draw_glass_edge`：沿 build_body_path 画两层描边（外淡冷白+内亮白），实时轮廓自动适配。
- `draw_specular`：白色径向渐变椭圆，clip 在 body path 内。

### 9.11 折射与透镜

**真背景折射**：ScreenCapture 每 100ms 抓屏（affinity 模式排除自身窗口），`_prepare_background()` 裁剪球后区域 → `lens.distort()` 按实时轮廓 720 点边缘表做凸透镜径向重映射（中心放大边缘压缩），形状自动适配圆球/椭球/水滴锥尖/膜凸起/压扁。

**伪折射**：轮廓内侧白色粗笔描边，clip 后只剩内侧一半（玻璃边缘聚光）。

**光标镜像倒影**：真实系统光标位图（cursor_capture.py），关于球面交点切线镜像，凸面镜成像（曲率由 edge_curvature 三点外接圆估计），柔光模糊。

### 9.12 屏幕抓帧（capture.py）

- affinity 模式：`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`，零闪烁，用户手动截图也截不到球。
- opacity 模式：抓帧瞬间 setWindowOpacity(0)，回退方案。
- **64 位安全**：所有 ctypes 调用必须显式声明 argtypes/restype，否则 64 位句柄被截断溢出。
- 后端可替换（未来 Windows Graphics Capture 录屏），`sample_global()` 接口不变。

### 9.13 光标抓取（cursor_capture.py）

GetCursorInfo→GetIconInfo→GetDIBits 读原生 32 位彩色位图，按 hCursor 句柄缓存。非 Windows 返回 None。

### 9.14 超椭圆菜单（menu.py + shapes.py）

- n=4 超椭圆（squircle），射线求交精确公式 `t = 1/((|dx/a|ⁿ+|dy/b|ⁿ)^(1/n))`。
- 64 个轮廓顶点按 open_amount 在圆形和超椭圆间 lerp。
- 膜变形在所有形变之后沿径向施加，圆形/圆角矩形通用。
- 菜单屏幕边缘避让：`screen_offset()` 检测超出四边则向屏幕内偏移（随 open_amount 缩放），形状中心/眼睛/文字/命中检测全部使用 `shape_center()`。
- 菜单项纯数据 `(label, callback)`，`add_item()` 添加。

### 9.15 透明窗口鼠标事件（重要 UX 约束）
- 窗口 1300×1300 远大于球（直径 72px），但**没有 setMask**，默认整个窗口矩形（含透明区域）都会接收鼠标事件，会挡住球下方的桌面/其他应用。
- **实现**：`SlimeBall._hit_body(gpos)` 用 `build_body_path(self).contains(QPointF(本地坐标/S))` 判定（注意 build_body_path 用内部坐标，窗口像素坐标要除以 S）。`mousePressEvent` 开头调用：左键/右键落在身体外一律 `e.ignore()` 穿透；MENU 状态下左键在菜单形状内交给 `menu.handle_click`，形状外穿透（不关闭菜单）。新增交互时不要依赖"窗口任意位置都能收到事件"。
- 拖动起始点（mousePressEvent 左键）也应在身体内才开始 DRAG，否则点透明区域会误拖球。

---

## 10. 渲染管线契约

### 10.1 两个画布

- **内部画布**（IW×IH，`Antialiasing=False`）：所有身体相关渲染，像素风。
- **屏幕画布**（窗口大小，**默认 `Antialiasing=False`**）：只画菜单文字；`menu.draw_text` 内部临时开启 `Antialiasing`/`TextAntialiasing`。倒影虽然在内部画布上但用 `SmoothPixmapTransform`。

### 10.2 绘制顺序（不可随意调换）

```
glow → bg_refraction → body → refraction → glass_edge → specular
→ cursor_mirror → ripples → particles → eyes
```
放大到屏幕后叠加 menu text。改顺序必须同步本文档。

### 10.3 clip 规则

- 每个需要限制在身体内的 draw_ 方法自己 `setClipPath(build_body_path(ctx))`，不假设外面已经 clip。
- glow/bg_refraction/refraction/specular/mirror clip 到 body path；body 直接 `drawPath(path)` 填充，无需 clip。
- **glass_edge 不 clip**：它是两层描边，外描边一半在身体外侧形成光晕，clip 会把外发光裁掉。
- ripples/particles/eyes 不 clip（涟漪和粒子可以在身体外，眼睛已被钳制在体内）。

### 10.4 QImage / numpy 缓冲区生命周期

- `QImage(data, ...)` 包装的是外部缓冲区，numpy 数组一旦被 GC，QImage 数据指针就悬空。
- **必须 `.copy()`** 脱离缓冲区：lens.py 的 `out.copy()`、cursor_capture.py 的 `img.copy()`。
- renderer.py 的 `self._grad_img = img` 是保活 numpy 引用的手段（防止 QImage 在 drawImage 前数据失效）。
- 以后任何 QImage 包装 numpy/ctypes 缓冲区都必须 copy 或保活引用。

### 10.5 QPainter 变换顺序

- **后调用的变换先作用于顶点**。
- 镜像倒影变换链：`rotate(t_deg) → scale(s, -s) → rotate(-t_deg)` = 关于切线镜像+缩放。scale 必须在对应 rotate 之前调用。

---

## 11. 命名约定

| 约定 | 含义 | 示例 |
|------|------|------|
| `_screen` 后缀 | config 中的屏幕像素值 | `max_bump_screen` |
| `_t` 前缀 | 弹簧目标值 | `_tpx, _tpy, _tdeform, _tangle` |
| `_v` 后缀 | 速度 | `px_v, deform_v, squash_v` |
| `_eye_` 前缀 | 眼睛系统字段 | `_eye_bx, _eye_rot` |
| `_bg_` / `_cursor_` 前缀 | 缓存 | `_bg_pix, _cursor_pm` |
| 无前缀 | 内部坐标值或无量纲系数 | `gravity, bump_cap` |
| 状态常量 | 小写字符串 | `'idle', 'menu'` |
| config 字段 | snake_case，与 SettingSpec.key 完全一致 | `eye_r_screen` |
| 私有方法 | 下划线前缀 | `_smooth_springs, _prepare_background` |

### 11.1 粒子坐标约定

粒子位置全是**内部坐标**。`emit(x, y, ...)` 的 x/y 必须已经除以 S。

### 11.2 ctx._spring() 模式

states.py 不 import physics，而是调 `ctx._spring(cur, vel, target, k, d)`（slime_ball 的 staticmethod，转发给 physics.spring）。新状态用弹簧走 `ctx._spring()`，不要自己 import。

---

## 12. 文件联动规则（加功能改哪些文件）

| 要加的东西 | 必改 | 可能改 |
|------------|------|--------|
| **新状态** | states.py（常量+updater+注册 STATE_UPDATERS） | shapes.py（特殊轮廓）、interaction.py（`_eye_target_for_state` 加眼睛目标）、config.py（阈值） |
| **新视觉层** | renderer.py（新 draw_xxx 方法）+ slime_ball.py（插入绘制顺序） | config.py（参数） |
| **新配置项** | config.py（dataclass 字段 + SettingSpec，编号规则见 §7） | 消费它的模块 |
| **新粒子发射点** | interaction.py 或 states.py（调 emit） | config.py（count/speed/prob） |
| **新菜单项** | slime_ball.py `_init_modules` 里 `menu.add_item` | menu.py（如需新布局能力） |
| **新表情** | renderer.py（加 `EXPR_*` 常量 + `_draw_eye_*` 方法 + `draw_eyes` 分发分支，见 §13.2） | config.py（新参数时）、interaction.py（位置变化时改 `_eye_target_for_state`） |
| **新几何形状** | shapes.py（build_body_path 加分支或新 build_xxx_path） | lens.py（一般自动适配）、renderer.py（渐变自动适配） |
| **改身体颜色/渐变** | config.py（body_fill_color/alpha、body_stops、glow_stops） | 无 |
| **改物理手感** | config.py（2xxx 段） | 无 |
| **改膜交互** | config.py（3xxx 段） | interaction.py（逻辑变更时） |
| **行为树/AI** | 新建 brain.py（实现 update(ctx, dt)），slime_ball.py 赋值 `self.brain` | states.py（加 WANDER 等自主状态） |

### 12.1 加新状态的完整 checklist

1. states.py 加常量 `XXX = 'xxx'`
2. 写 `_update_xxx(ctx, gpos)`，末尾设 `ctx.body_cx/body_cy`
3. 注册进 `STATE_UPDATERS`
4. 转换条件写进 `_check_drag_transitions` 或源状态函数
5. 如需特殊轮廓，在 `shapes.build_body_path` 加分支
6. 如需压扁，在 `build_circle_path` 的 squash 条件里加状态名
7. 如需特殊眼睛位置，在 `interaction._eye_target_for_state` 加分支
8. 如需新参数，在 config.py 注册（见 §7.2）
9. 如需支持菜单快照，在 slime_ball.py 的 `_menu_snapshot` 字典里加字段

---

## 13. 扩展指南

### 13.1 行为树

```python
class Brain:
    def update(self, ctx, dt):
        ctx.expression = 'happy'
        ctx.desired_vx = ...
w.brain = Brain()
```
默认 `brain=None`，零开销。`dt` 是真实秒间隔。brain 只读状态+写 expression/desired_v，不许直接改几何。

### 13.2 加表情

`draw_eyes` 按 `ctx.expression` 分发到独立的 `_draw_eye_*` 方法，当前已实现：

| expression | 常量 | 方法 | 形状 |
|---|---|---|---|
| `'normal'` | `EXPR_NORMAL` | `_draw_eye_normal` | 实心椭圆（默认） |
| `'squeeze'` | `EXPR_SQUEEZE` | `_draw_eye_squeeze` | `><` 眯眼（鼻侧汇合成尖的两条粗线段） |
| `'hollow'` | `EXPR_HOLLOW` | `_draw_eye_hollow` | 空心椭圆环（外椭圆挖去内椭圆，OddEvenFill） |

加新表情的步骤：
1. 在 `renderer.py` 顶部加 `EXPR_XXX = 'xxx'` 常量。
2. 写 `_draw_eye_xxx(self, p, ctx, eye_r, eye_r_y, color)` 方法，在 `_eye_lx/ly`、`_eye_rx/ry` 处画形状；形状必须轴对齐（不随 `_eye_rot` 旋转，见 §9.4）。
3. 在 `draw_eyes` 的 if/elif 链里加分支。
4. 若有可调参数，按 §7.2 在 config.py 5xxx 段加字段 + SettingSpec（当前 5015/5016 已被 squeeze/hollow 占用，新参数从 5017 起）。
5. 若表情需要改变眼睛**位置**（不只是形状），再改 `interaction._eye_target_for_state`；纯形状变化不要动 interaction。

设置表情：`w.expression = 'squeeze'`（brain 里 `ctx.expression = ...`）。未识别的值按 normal 处理。

### 13.3 交互设置界面

- 直接改 `w.cfg.xxx`。
- 改几何类参数后必须按顺序重建：
  1. 改 `win_size`：先 `w.resize(new_size, new_size)`，再调 `w._init_geometry()`（_init_geometry 用 self.width()/height() 算 IW/IH，不先 resize 不生效）。
  2. 改 `radius_screen`：调 `w._init_geometry()` 后**必须同步 `w.boundary.R = w.cfg.radius_screen`**（boundary 在 _init_modules 中一次性创建，_init_geometry 不更新它）。
  3. 改 `pixel_scale`：调 `w._init_geometry()`。
  4. 改 `menu_font_size_screen`：需重建 `SlimeMenu`（QFontMetrics 在构造时固化）。
- 改 `screen_geo`（分辨率变化/多显示器）后调 `w.boundary.update_geometry(w.screen_geo)`。
- 存档：`dataclasses.asdict(w.cfg)` → JSON；加载后重建 SlimeBall 或逐字段赋值。QColor 不能直接 JSON 序列化，存 (r,g,b,a) 元组；加载时 eye_color 要 `QColor(r,g,b,a)` 还原，particle_colors 要逐元素 `QColor(...)` 还原。
- 设置菜单遍历 `get_editable_settings(cfg)` 自动生成 UI，visible_if 自动处理条件显隐。

### 13.4 单测

boundary.py、physics.py、shapes.py、lens.py 不依赖 QWidget 实例（physics 用 QPainterPath、lens 用 QImage，均不需 QApplication），可直接 pytest：
- boundary：直边/四角/连接点法线连续/高速越界 clamp
- physics：spring 收敛、angle_diff 边界、lerp_angle
- shapes：build_teardrop_path 各 tip 距离、prim_tentacle_path 梯形生成、_union_paths 并集后处理、build_combined_body_path 单/多/重叠/跨零触手+非星形轮廓（哑铃）
- lens：_edge_table 角度单调/半径正、distort 输出尺寸与透明区

---

## 14. 离屏测试方法

```python
import os; os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
app = QApplication([])
from slime_ball import SlimeBall
w = SlimeBall(); w.show()
w.grab()          # offscreen 下 repaint() 不触发 paintEvent，用 grab()/render()
```

- offscreen 屏幕默认 800×800。
- 测 DRAG 态需设 `w.press_time = time.time()` 否则会立刻切 HANG。
- 窗口位置用 `move(cx_s - cx*S, cy_s - cy*S)` 把球心放到目标屏幕坐标。
- Windows API（SetWindowDisplayAffinity/GetCursorInfo）在 Linux 离屏环境无法测试，只能验证编译通过和非 Windows 回退路径。

---

## 15. 环境坑

- **PySide6 安装**：清华源没有，必须 `pip install PySide6 -i https://pypi.org/simple/`。
- **64 位 Windows 句柄**：所有 ctypes 调 Win32 API 必须声明 argtypes/restype，否则 HBITMAP/HWND/HDC 等 64 位句柄被截断为 32 位，导致 OverflowError 或静默失败。
- **numpy 是硬依赖**：lens.py 顶层 import numpy，renderer.py 方法内 import numpy；只装 PySide6 会 ImportError。
- **Wayland（Linux）抓屏黑屏**：capture.py 的 opacity 模式用 `screen.grabWindow(0)`，在 Wayland 会话下通常返回黑屏；X11 正常。affinity 模式仅 Windows。
- **多显示器**：boundary 约束已支持多屏（`_update_screen_geo` 按球心所在屏幕切换 screen_geo）；capture._grab 用 `screenAt(center)` 抓球心所在屏幕。球跨屏时折射背景可能错位（单屏抓取限制，DEV.md §11.1 已记录）。
- **QPointF 位置**：在 PySide6.QtCore 不在 QtGui。
- **offscreen repaint**：repaint() 不触发 paintEvent，用 grab()/render() 或手动调 update_state + 直接 QPainter 渲染。

---

## 16. 当前视觉规格

- 主色：半透明天蓝色（body_stops 中心 135,206,250 alpha185 → 边缘透明），平涂 (135,206,250) alpha50
- 辉光：形状感知渐变，中心 (110,190,255)，凸起+40/凹陷-18/FLY+20/FALL 随 squash+35 alpha
- 眼睛：深藏青 (12,42,88,235)，无眼白/无高光/无阴影，椭圆横半径 4 内部；默认 `normal` 实心椭圆，`squeeze` 为 `><` 眯眼（笔画比 0.55），`hollow` 为空心椭圆环（内轴=外轴×2/3）
- 无黑色描边、无纹理，中心到边缘 alpha 渐变
- 像素块 PIXEL=2
- 重力：悬挂 2.86（内部/帧²），下坠 0.8（屏幕/帧²）
- 倒影：真实光标图案，凸面镜镜像+柔光模糊(0.65)，放大倍率基数 1.8（实际 scale = clamp(m×1.8, 0.3, 1.2)，m 为凸面镜放大率，随边缘曲率变化）
- 菜单：右键本体变形为 n=4 超椭圆，形状感知渐变，眼睛平滑上移，纯文字选项

---

## 17. 未来计划：感知-决策-意图-执行架构

计划把自主行为（眼睛交互、漫游、触手）拆成四层，决策层可替换为行为树或 LLM。核心原则：**决策层只往 ctx 写"意图"（纯数据），执行层读意图并做物理平滑**，BT 和 LLM 填同一份意图字段。

### 17.1 模块划分
| 模块 | 层级 | 职责 |
|------|------|------|
| `slime/perception.py` | Layer 0 | 从原始指针/窗口状态派生高级事实写到 ctx：指针悬停身体时长、空闲时长、速度档位、在屏内/外、最近点击节奏。不做决策。 |
| `slime/brain.py` | 插件层（不 import 包内模块，只认 ctx；可 import states 常量） | 行为树宿主 + 未来 LLM 唯一入口。读 perception 事实，写意图。`slime_ball` 持有实例，每帧 `brain.update(ctx, dt)`。 |
| `slime/tentacles.py` | Layer 1（依赖 physics） | 触手段链弹簧物理与目标管理，给 shapes 提供控制点/线段。 |
| `states.py` | Layer 0 | 新增 WANDER 状态，读 `desired_vx/vy` 移动。 |
| `shapes.py` | Layer 1 | `build_body_path` 增加触手分支（切线+圆角，见 §17.4）。 |
| `interaction.py` | Layer 2 | 眼睛系统增加脑控凝视目标与眨眼动画。 |

### 17.2 意图字段（ctx 上的纯数据 schema）
| 字段 | 类型 | 含义 | 消费者 |
|------|------|------|--------|
| `expression` | str | 眼睛形状（已实现 normal/squeeze/hollow） | renderer.draw_eyes |
| `poly_sides` | int | 主体多边形边数，0=圆（已实现） | shapes.build_circle_path |
| `poly_morph` | float | 多边形变形混合 0~1（已实现） | shapes.build_circle_path |
| `tentacles` | list[dict] | 触手参数列表（已实现，见 §17.4.5） | shapes.build_body_path |
| `desired_vx, desired_vy` | float | 自主移动期望速度（屏幕像素/帧） | states.WANDER |
| `gaze_x, gaze_y` | float/None | 凝视目标（内部坐标）；None=默认跟随 | interaction.update_eye_base |
| `tentacle_targets` | list | 触手目标线段列表（未来 tentacles.py 物理层用） | tentacles.py |

LLM 将来输出 JSON 填入这些字段即可驱动，不需要碰执行代码。

### 17.3 tick 顺序（paintEvent 中的插入点）
```
_fetch_cursor_pixmap → _update_mouse_velocity → update_state
→ perception.update(ctx)          # 新增：派生事实
→ brain.update(ctx, dt)           # 已有钩子：写意图
→ compute_membrane → update_eye_base（读 gaze）→ _smooth_springs
→ tentacles.update(ctx, dt)       # 新增：触手物理
→ ... → build_body_path（读 tentacles）→ 渲染
```

### 17.4 通用二维形状超椭圆平滑（核心几何原语）

**问题**：给定任意不平滑封闭图案（多边形折线，边之间可为任意夹角），求它的平滑版本——每个尖角用超椭圆曲线圆滑，直边保留。这是触手、耳朵、尾巴等一切"圆身+突出物"外形的统一构造方法。

**已实现**：`_corner_blend_points`（17.4.1）、`smooth_polygon`（17.4.2）、`_rounded_rect_edge`（17.4.3）、平顶水滴（17.4.4）、纯梯形触手+布尔并集 `prim_tentacle_path`/`_union_paths`/`_resample_by_angle`（17.4.5）。

#### 17.4.1 斜坐标超椭圆圆角（任意夹角）

顶点 V，两条边方向单位向量 e_prev、e_next（从 V 分别指向前一顶点和后一顶点，夹角任意）。圆角大小 s（沿每条边后退的距离），幂次 n。

圆角曲线在斜坐标 (u,v) 中为（P = V + u·e_prev + v·e_next，u,v ∈ [0,s]）：

```
(s - u)ⁿ + (s - v)ⁿ = sⁿ      即      (1 - u/s)ⁿ + (1 - v/s)ⁿ = 1
```

**注意中心在 V+s·e_prev+s·e_next（偏移后的内角点），不是 V。** n=2 且两边垂直时退化为标准圆弧倒角（圆心在 V+s·e_prev+s·e_next，半径 s）；非直角时 n=2 为斜坐标椭圆弧（仍 G1 连续）；n=4 更方（squircle 感）；n=1 是直切角；n→∞ 回到尖角。

两端点为 P_prev = V+s·e_prev（入边）、P_next = V+s·e_next（出边），曲线在端点处切线分别沿 -e_prev、e_next，与两条直边 **G1 连续**。

采样（k=0..seg，t 从 1 到 0，输出从 P_prev 到 P_next）：

```
u = s·t
v = s·(1 - (1-(1-t)ⁿ)^(1/n))
P = V + u·e_prev + v·e_next
```

#### 17.4.2 封闭多边形平滑算法（已实现）

`smooth_polygon(vertices, sizes, n, seg)`：对凸多边形顶点列表，每顶点用 17.4.1 生成圆角点列，相邻圆角间留直边端点。返回点列表可喂 `smooth_path`。

正多边形身体变形用 `_polygon_edge_radii(cx, cy, sides, R, corner_s, n, rotation)` 建角度→半径查找表（圆角点+边中点），`build_circle_path` 逐采样角用 `_interp_angle` 线性插值半径，在圆（半径 R）与多边形间按 `poly_morph` 径向混合。偶数边多边形旋转 π/sides 使顶边水平（正方形不呈菱形）。

#### 17.4.3 轴对齐矩形+超椭圆圆角（特例，已实现）

`_rounded_rect_edge(cx, cy, hw, hh, corner_s, n, dx, dy)`：射线与轴对齐圆角矩形求交。
- 直边（射线在到达内缩线 iw=hw-s / ih=hh-s 之前命中外边界）用解析解。
- 圆角区二分求解 `(|dy|t-(hh-s))ⁿ + (|dx|t-(hw-s))ⁿ = sⁿ`（32 次迭代）。
- corner_s=0 退化为尖角矩形。
- MENU 状态的圆形→圆角矩形形变用此函数按角度射线求交后插值（替换旧的 Lamé 超椭圆 `_superellipse_edge`）。

#### 17.4.4 触手/提起构造（圆 + 线段 + 圆角，已实现）

每条触手由一条圆外线段定义：
1. 线段两端点分别对圆作外切线（`_outer_tangent`，取离另一端点较远的切点），切线角 α=acos(R/d)，**不是 asin**。
2. 轮廓 = 远侧圆弧 + 切线段 + 端点超椭圆圆角 + 线段 + 端点超椭圆圆角 + 切线段。
3. **提起/水滴为平顶台型+圆**（`build_teardrop_path`）：锚点 A 处为垂直于悬挂方向的线段，半宽 w = `teardrop_tip_width_screen`(11005, 默认 8 屏幕像素) × smoothstep；两端用 `_corner_blend_points` 圆角（ratio=11006, n=11007）。w=0 时退化为尖顶。
4. **触手复用同一几何**（`_teardrop_geometry` 共享函数，§17.4.5）：水滴画远侧圆弧+帽（单路径替换整个身体），触手将帽插入圆形点列替换近侧弧（单一路径，无内部边缘）。多触手按角度排序插入。
5. 因 §9.7 规定 build_body_path 是形状唯一真相源，触手加进去后辉光/身体/折射/透镜边缘表/眼睛钳制自动适配。

#### 17.4.5 台型触手（已实现）

触手是**本体轮廓的变形**，不是附加部件。`build_circle_path` 生成圆形点列后调 `_insert_tentacle_caps(ctx, pts)`：

- `_tentacle_cap_points(ctx, tc, cx, cy, R)` 计算单个触手的帽点列：
  - 锚点 A = (cx,cy) + eff_dist·(cos θ, sin θ)，θ = `tc['base_angle']`；eff_dist = R + (tip_dist−R)·growth。
  - A 处平顶线段垂直于径向（半宽 tip_hw），两端点各对圆作外切线（`_outer_tangent`），端点用 `_corner_blend_points` 超椭圆圆角。
  - 切线角 α=acos(R/eff_dist)，T_right 在 θ−α、T_left 在 θ+α。
  - 返回 (a_right, a_left, cap_pts)，cap_pts 按 CCW 顺序：T_right → 右切线（3 个等距插值点保证 smooth_path 下接近直线）→ 反向圆角点 → 左切线（3 个插值点）→ T_left。
- `_insert_tentacle_caps` 遍历圆形采样角：跳过落在近侧弧 [a_right, a_left] 内的圆点，在 a_right 处插入帽点列。多触手按起始角度排序；跨越 0/2π 的触手在点列末尾插入。
- 最终 `smooth_path` 生成**单一闭合路径**——无内部边缘、无弦线、无 addPath、无需 WindingFill。
- 水滴和触手共用 `_teardrop_geometry()` 计算切线点和圆角点。
- `growth`（0~1）控制伸出：growth=0 时 A 贴圆面返回 None；growth=1 时 A 在 tip_dist 处。收回时 smoothstep 自动收窄平顶。
- `base_angle` 像秒针一样绕圆心旋转（由 demo/brain 每帧写入），可正可逆。
- 参数：tip_hw=台顶半宽（演示用 8 屏幕像素全宽→半宽 2 内部），tip_dist=锚点距圆心（演示用 72 屏幕像素→36 内部）。圆角复用 teardrop_corner_ratio(11006)/teardrop_corner_n(11007)。

### 17.5 待办
- [x] 修复 `build_teardrop_path` 切线角公式：`asin(R/tip)` → `acos(R/tip)`。
- [x] shapes.py 加 `_corner_blend_points`（17.4.1）和 `_rounded_rect_edge`（17.4.3）。
- [x] 提起/水滴改为平顶台型+圆（11005-11007），MENU 改用圆角矩形（9017）。
- [x] shapes.py 加 `smooth_polygon`（17.4.2）+ 多边形身体变形（poly_sides/poly_morph）。
- [x] shapes.py 加 `_insert_tentacle_caps` 台型触手（17.4.5，复用 _teardrop_geometry），build_circle_path 插入点列。
- [x] demo.py 脚本化演示控制器 + 右键菜单「演示」入口。
- [ ] perception.py：指针事实派生。
- [ ] brain.py：轻量 BT 骨架（Selector/Sequence + 黑板 ctx）。
- [x] ~~states.py：WANDER 状态~~。**设计变更**：未新增独立 WANDER 状态，改为 `wander.py`（WanderController）复用 IDLE/FLY/STICK 三态实现自主循环——IDLE 发呆倒计时后随机方向起飞→FLY 定时换航向+巡航速度维持→撞墙 STICK→沿圆角矩形边缘巡逻→计时弹离→FLY。漫游模式下 FLY 不因低速转 IDLE（`wander_active` 守卫）。详见 §17.7。
- [ ] tentacles.py：触手段链弹簧物理（当前 prim_tentacle_path 为即时纯梯形几何，无物理）。
- [ ] interaction.py：凝视目标 + 眨眼请求消费。

### 17.6 demo.py（脚本化演示）

`slime/demo.py` 是 Layer 2 模块，实现 `Demo` 类和 `SEQUENCE` 步骤表。右键菜单「演示」调用 `demo.start(ctx)`，paintEvent 中 `demo.update(ctx, dt)` 在状态机之后、brain 之前执行。

- Demo 启动时强制 IDLE 并清零物理速度（`_freeze`），用户点击身体时 `demo.stop()` 中断并复原所有意图字段。
- 每步是 `(type, params, duration)` 三元组，类型包括 `hold/expr/tentacle/poly/poly_to`，各类型有独立的生长-保持-收回时间曲线。
- Demo 相当于一个脚本化 brain，只写意图字段（§17.2），不碰物理/渲染。未来 brain.py 可复用同样的字段和接入点。


### 17.7 wander.py（自主漫游）

`slime/wander.py` 是 Layer 2 模块，实现 `WanderController`。右键菜单「漫游」切换开关，`_tick` 中在状态机之后、brain 之前调用 `wander.update(ctx, dt)`。与 demo 互斥（启动一个会停止另一个），用户左键点击身体时停止。

自主循环：`IDLE 发呆(1.5~4s) → FLY 自由飞 → 撞墙 STICK → 沿边巡逻(2.5~6s) → 弹离墙壁 → FLY → ...`

- **IDLE**：倒计时结束后随机方向起飞，速度 wander_fly_speed。
- **FLY**：每 0.8~2.5s 选一个新目标航向（当前航向 ±wander_steer_drift 弧度），每帧最多转 wander_fly_steer 弧度；同时把速率拉回巡航速度抵消 fly_damping。漫游模式下 FLY 不因低速转 IDLE（`getattr(ctx,'wander_active',False)` 守卫）。
- **STICK**：沿边缘切线移动（切线=法线旋转90°，cruise_dir ±1 选顺时针/逆时针），用 `boundary.constrain` 贴边——直边滑动、圆角自然转向；边/角变化时更新 stick_side/nx/ny。倒计时结束后向内法线 70%+切线 30% 方向弹离。
- 仅在 IDLE/FLY/STICK 下行动；DRAG/HANG/MENU/RELEASE/FALL 时不干预。
- 配置段 13xxx（CAT_BEHAVIOR="行为/漫游"）。

#### 17.7.1 漫游动效：台型变形 + 边缘行波

漫游移动时（FLY/STICK），WanderController 除写状态/速度外，还写三个动效意图字段：

| ctx 字段 | 类型 | 含义 | 消费者 |
|---|---|---|---|
| `wander_shape` | float 0~1 | 台型变形量（平滑后） | shapes.build_circle_path |
| `wander_dir_x/y` | float | 平滑前进方向单位向量 | shapes.build_circle_path |
| `wander_waves` | list[float] | 行波相位列表（0=前方，1=后方） | shapes.build_circle_path |

**台型变形（DEV §17.4.4 超椭圆几何）**：前进方向的反方向（后方）`wander_shape_tip_dist`(13012, 默认 1.6)×R 处放一条长 `2×wander_shape_tip_hw`(13013, 默认 0.25→全宽 0.5R) 的平顶线段，两端对圆作外切线（`_outer_tangent`，α=acos(R/d)），端点用 `_corner_blend_points` 超椭圆圆角（ratio=13014, n=13015）。轮廓 = 前方圆弧 + 切线段 + 超椭圆圆角 + 平顶线段 + 超椭圆圆角 + 切线段。复用 `_teardrop_geometry`（smooth_range=0 不平移收窄），shapes.py 新增 `_wander_cap_edge` 对帽折线（T_left→cap_pts→T_right）逐段射线求交，在圆半径与帽交点间按 `wander_shape` 径向 lerp。变形量按速度指数平滑（13016），停止时衰减回 0。

**边缘行波**：每隔 `wander_wave_interval`(13020) 秒从前方（前进方向与边缘交点）发射一个波，两个波峰分别沿顺/逆时针边缘传播，相位 0=前方、1=后方（π 弧度），到后方消失。每波峰为高斯角分布（σ=`wander_wave_width` 13018），振幅包络 sin(π·phase) 淡入淡出，波幅 `wander_wave_amp`(13017)，波速 `wander_wave_speed`(13019, 弧度/秒)。在 build_circle_path 中所有形变（含膜变形）之后沿径向叠加。

**撞墙停顿**：FLY→STICK 瞬间设 `wander_stick_pause`(13021, 默认 0.35s) 倒计时，期间 `_update_stick` 不沿边移动、不重置巡逻计时，让 `stick_at` 触发的 squash 挤压回弹自然播放；停顿结束后才选方向开始巡逻。非漫游 FLY 撞墙不受影响（立即 STICK）。

动效意图字段在 stop() 时清零；DRAG/HANG/MENU 期间变形衰减、已有波继续传播消失、不发射新波。

---

## 18. 变更日志

### v0.1.9.1（2026-08-26）
触手构造算法全面重构为「布尔并集 + 广义超椭圆平滑」：
- **算法变更**：从 v0.1.9 的角度扫描外包络改为 QPainterPath.united() 布尔并集 + 广义超椭圆公式 Σⱼ(r/dⱼ)ⁿ=1 等值线平滑。布尔并集天然处理任意数量触手重叠，无内弦空洞；超椭圆平滑保留触手帽精细形状（平顶/圆角）。
- **新增配置项**（2037-2039）：`union_superellipse_r`（默认1.5，超椭圆参数r）、`union_superellipse_n`（默认3.0，超椭圆指数n）、`union_smooth_enabled`（默认True，启用开关）。
- **新增函数**：`_build_circle_qpath`、`_build_tentacle_qpath`、`_extract_path_segments`、`_sum_superellipse`（numpy向量化）、`_superellipse_union_pts`、`_resample_union_by_angle`。
- **可扩展性**：未来三个触手、耳朵、尾巴等任意突出物，只要能构造 QPainterPath，都能通过 united() 合并+超椭圆平滑统一输出。
- **文档**：DEV.md §9.7 触手算法说明更新，新增 §9.7.1「布尔并集与广义超椭圆平滑」详细说明（含公式、实现流程、配置项、可扩展性）。

### v0.1.9（2026-08-26）
三项功能修改：
- **HANG 弹簧最长长度限制**：新增 `hang_max_length`（2036，默认 4.0×R = 两倍直径）。`_update_hang` 弹簧积分后钳制水滴质心(bx/by)到锚点(cx/cy=鼠标)的距离，防止大范围快速甩动时弹簧拉得过长。
- **漫游 FLY 撞墙粘滞效果增强**：WanderController 检测到 FLY→STICK 时重设 `squash=stick_impact_squash`，并在 `wander_stick_pause` 停顿期间每帧冻结 squash 为撞击压扁量（覆盖 `_update_stick` 的弹簧回弹）。停顿结束后 squash 自然回弹到 `stick_squash_target`，实现"撞墙→明显粘滞压扁→停顿→回弹到巡逻压扁"的视觉流程。
- **触手重合空洞修复（角度扫描外包络算法）**：`_insert_tentacle_caps` 从"逐个插入帽点列"重写为"角度扫描外包络"。收集所有触手帽点列（相邻点间线性插值加密），构建 8x 过采样的「角度→最大半径」查找表，对每个采样角度取圆半径 R 与所有触手帽半径的最大值作为轮廓半径。任意数量触手重叠时自动取联合外包络，从根本上消除内弦空洞。未来三个触手或 brain.py 传入复杂形状都能正确合并。DEV.md §9.7 同步更新。

### v0.1.8-reviewfix（2026-08-26）
审查问题全面修复：
- **版本一致性**：`__init__.py` `__version__` 从 0.1.6 同步到 0.1.8；清理发布包中混入的 `__pycache__/*.pyc`；新增 README.md / requirements.txt / pyproject.toml 标准项目文件。
- **文档补全**：DEV.md §2 目录结构补入 demo.py / wander.py；§6.12 意图字段表补入 wander_shape / wander_dir_x / wander_dir_y / wander_waves；§17.5 WANDER 状态标记为已实现（复用 IDLE/FLY/STICK 三态方案，非独立状态）；变更日志测试数量从 68 修正为 63。
- **代码可维护性**：`build_circle_path()` 拆分为独立形变函数（wake / 漫游台型 / 漫游行波 / FLY 拉长 / STICK/FALL 压扁 / MENU 圆角矩形 / 多边形 / 膜变形 / 触手插入），每步可单独测试；`compute_membrane()` 添加详细文档注释；`draw_cursor_mirror()` 提取曲率估计辅助函数 `_estimate_edge_curvature()`；`_start_demo()` 保留暴力重置但添加详细注释说明与 `_toggle_wander()` 的设计差异（demo 需立即 IDLE，wander 可在任意状态工作）；shapes.py 添加详细模块级与函数级注释。
- **鲁棒性修复**：wander.py 动效帧率缩放 3 处 bug 修复（方向平滑/变形平滑/行波推进从 `系数*dt*dt_scale` 改为 `系数*dt_scale`，消除 dt² 导致的帧率相关变速）；`_tentacle_cap_points()` 添加缺字段 KeyError 保护（`.get()` 默认值）；`_hit_body()` 异常改用 logging 限流输出而非 traceback 刷屏；capture.py opacity 模式 `processEvents` 排除用户输入事件（`ExcludeUserInputEvents`）；FALL 水平钳位缓存进入时的屏幕宽度，防跨屏 gw 突变；SlimeConfig 添加 `__post_init__` 合法性校验（radius_screen / pixel_scale 非零正）。
- **测试增强**：新增 wander.py 单元测试（启停/IDLE→FLY/STICK 巡逻/动效意图/帧率无关性）；新增 lens.distort() 输出尺寸与透明区测试；新增非 Windows 回退路径测试；test_smoke.py 兼容 pytest 运行；新增边界条件测试（极小/极大半径、多触手、触手跨 0/2π、菜单超四边、FALL 靠边松手、高 DPI 抓帧）。
- **性能优化**：finalize_eyes / _shape_gradient / draw_cursor_mirror 中函数内 import 提升到模块级（numpy / _edge_table）；多边形查找表按参数帧间缓存（poly_sides/poly_morph 不变时复用 angles/radii）。
- **配置系统**：particle_sizes / glow_stops / body_stops 的 vtype 从 "str" 修正为 "tuple"；新增 QColor 序列化工具函数 `qcolor_to_tuple()` / `qcolor_from_tuple()`。
- **死代码清理**：删除 shapes.py 末尾未被引用的 `ray_edge_distance()` 和 `edge_curvature()`（renderer 已改用边缘表+内联曲率）；删除 renderer `_draw_eye_squeeze` 中未使用的 `import math as _m`；draw_body 的 alpha_mul 参数投入使用（菜单关闭动画中可做淡出）；wander.py 魔法数字（巡航维持系数 0.08、弹离比例 70%/30%、demo 中 tip_hw/tip_dist）入 config（13022-13025）。

### v0.1.7（2026-08-25）
- 中间版本号同步：压缩包命名从 v0.1.6 升级到 v0.1.7，代码内容与 v0.1.6-reviewfix 一致（版本号先行，为后续 reviewfix 做准备）。

### v0.1.3-demo（2026-08-24）

- **新增 `slime/demo.py`**：脚本化演示控制器，右键菜单「演示」触发，循环播放表情/触手/多边形序列。
- **多边形身体**：`smooth_polygon` + `_polygon_edge_radii` + `_interp_angle`（shapes.py），ctx.poly_sides/poly_morph 控制，支持 3/4/5/6 边正多边形超椭圆圆角。
- **台型触手**：`_insert_tentacle_caps`/`_tentacle_cap_points`（shapes.py），触手帽插入圆形点列替换近侧弧，生成单一闭合路径（无内部边缘，非 addPath 附加）。与水滴共用 `_teardrop_geometry`，base_angle 像秒针旋转，growth 控制伸出。废弃螺旋触手方案及 config 11010/11011（编号永不复用）。
- **config 新编号**：11008 poly_corner_ratio、11009 poly_corner_n。11010/11011 随螺旋触手废弃，编号留空不复用。
- 测试增至 63 项（+18）。

### v0.1.6-reviewfix（2026-08-25）
审查问题修复：
- **帧率无关物理**：引入 `REF_DT=1/60s` 基准和 `ctx.dt_scale`，弹簧/重力/阻尼/lerp/粒子/涟漪全部按 dt_scale 缩放（physics.spring 新增 dt_scale 参数；指数阻尼用 `c**dt_scale`）；鼠标速度归一化到 60fps 等效像素/帧。60fps 下手感不变，卡顿/高刷屏不再变速。
- **物理/渲染解耦**：物理更新抽到 `_tick()`，QTimer 驱动 `_frame()`（窗口遮挡时物理仍推进）；paintEvent 只渲染，无 timer tick 时用固定 REF_DT 补一帧（测试确定性）。
- **body path / edge table 帧缓存**：`begin/end_body_path_cache`、`begin/end_edge_table_cache`，一帧只构造一次 QPainterPath 和 720 点边缘表（原来 10+ 次）。
- **形状渐变距离场缓存**：`_shape_gradient` 的 mgrid/hypot/arctan2/interp 结果按帧缓存，glow+body 只算一次距离场；QImage 返回前 `.copy()` 脱离 numpy 缓冲区，不再依赖脆弱的 `self._grad_img` 保活契约。
- **光标倒影性能**：draw_cursor_mirror 改用边缘表 O(1) 查半径 + 三点外接圆估计曲率，替代每帧 60 次 `path.contains` 二分。
- **多显示器边界**：`_update_screen_geo` 按球心所在屏幕切换 screen_geo/boundary（capture 已用 screenAt）。
- **高 DPI 光标**：cursor_capture 检测系统 DPR，位图和热点缩放到 96 DPI 逻辑像素。
- **光标缓存上限**：`_cache` 上限 64 条，超过清空，防止长时间运行缓慢增长。
- **_hit_body 异常兜底改为放行**：build_body_path 抛异常时返回 False（不再让整个 1300×1300 窗口吞掉鼠标事件），并打印 traceback 暴露 bug。
- **FALL 水平安全钳位**：下坠过程中钳住球心 x 到屏幕内。
- **demo._freeze 重置 dragging**：消除状态机一帧竞争窗口。
- **新增 wander.py 自主漫游**：右键菜单「漫游」开关。IDLE 发呆→FLY 自由飞（定时换航向+巡航速度维持）→撞墙 STICK→沿圆角矩形边缘巡逻（boundary.constrain 贴边，直边滑动/圆角转向）→计时弹离→循环。新增 13xxx 配置段和 CAT_BEHAVIOR 分类。FLY 漫游时不因低速转 IDLE。与 demo 互斥，用户交互时停止。
- **漫游台型变形**：移动时后方拉平为台型（平顶线段+外切线+超椭圆圆角），复用 `_teardrop_geometry`/`_corner_blend_points`（DEV §17.4.4）；shapes.py 新增 `_wander_cap_edge` 射线求交，按 wander_shape 径向混合。配置 13011-13016。
- **漫游边缘行波**：从前方发射、沿两侧边缘传播到后方消失的高斯波峰，sin 包络淡入淡出。配置 13017-13020。
- **撞墙停顿过渡**：漫游 FLY 撞墙后停顿 wander_stick_pause(13021) 秒再沿边巡逻，让挤压回弹播放。
- **菜单状态恢复修复**：`_toggle_wander` 不再清空 `_menu_snapshot`/强制 IDLE，改为调 `menu.close()` 走正常关闭动画恢复开菜单前状态（STICK/IDLE/FLY）。
- **演示序列**：原 blink 眨眼步骤改为 `expr: squeeze`（对角眯眼）；彻底移除 blink_phase 字段及渲染逻辑（slime_ball/demo/renderer 三处），防止误判。
- **代码质量**：config 显式标注 7001 空号；11005 vtype int→float（与 dataclass float 字段一致）；9012 menu_screen_edge_margin 投入使用（菜单距屏幕边缘余量）并改为 editable；particles 用颜色索引+预构造 QColor 避免每帧 QColor 拷贝；_init_membrane_state 中 _tdeform/_tangle 移到 _t 字段组。
