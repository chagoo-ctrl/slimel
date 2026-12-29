# 像素水球悬浮球 · 开发文档

PySide6 透明置顶悬浮窗：像素风天蓝色发光水球，弹性膜交互、长按悬挂水滴、甩出撞边粘墙、松手下坠弹跳、右键本体变形菜单、Liquid Glass 折射与光标倒影。

本文档记录架构、坐标系统、模块依赖、ctx 属性契约、状态机、渲染管线、配置注册表规则、文件联动规则、命名约定与扩展方式，让第一次接触本项目的人也能快速上手并安全修改。

---

## 1. 运行

```bash
# 必须在 slimel/ 目录下运行（包外代码用 from slime import ... 绝对包导入）
pip install PySide6 numpy   # PySide6 必须用官方源 -i https://pypi.org/simple/，清华源没有
python slime_ball.py
```
- **导入约定（v0.1.19 回真）**：**包内**（`slime/` 下各模块互相引用）一律用**相对导入**
  （`from .physics import spring`、`from .shapes import build_body_path`）；**包外**
  （`slime_ball.py`、`test_*.py`）才用**绝对导入**（`from slime.xxx import ...`）。
  `test_architecture.py::test_package_internal_imports_are_relative` 固化此约定。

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
├── config/              集中配置（阶段五去巨型化，Layer0；对外 from slime.config import ... 公开面不变）
│   ├── config.py        SlimeConfig dataclass（运行时实际值 + __post_init__ 合法性钳位）
│   ├── spec.py          SettingSpec 设置项元数据规格（frozen dataclass）
│   ├── color.py         qcolor_to_tuple / qcolor_from_tuple（QColor ↔ 可序列化元组）
│   ├── settings_table.py  CAT_* 分类常量 + SETTINGS 规格表（与 dataclass 字段双写一致，护栏看守）
│   ├── query.py         get_editable_settings / get_setting_by_id / get_settings_by_category
│   └── __init__.py      包统一公开面（SlimeConfig/SettingSpec/SETTINGS/三个查询/qcolor/CAT_*）
├── gfx/                 通用绘制地基（Layer0 最底，只依赖 QtCore/QtGui，详见 §3.2）
│   ├── primitives.py    零 ctx 路径原语：circle/rect/rounded_rect/squircle/polygon/triangle
│   ├── smooth.py        点列→二次贝塞尔平滑闭合路径 smooth_path（自 physics 迁入，F2）
│   ├── text_path.py     文字→居中/对齐路径（合并 menu/form 两份，F3）
│   ├── pen.py           with_alpha / rounded_pen 颜色笔刷工厂（F4）
│   ├── paint_kit.py     投影→描边→填充 三件套（F5，menu/form 共用）
│   ├── glyphs.py        具名语义图元 + 注册表（disc/ring/check/chevron/arrow/slime…，F6）
│   └── __init__.py      gfx 统一 re-export 面
├── ui/                  通用界面内核（阶段 C，Layer0；config/style/box 可被一切面板复用，
│   │                     通用层禁止反向依赖 ui/menu，详见 §3.3）
│   ├── config.py        联邦配置切片 UILayout(14)/UITheme(20)/UIConfig（clamp/to_dict/from_dict，零 Qt）
│   ├── style.py         样式级联内核：PseudoState/Cascade/compute_style/menu_item_cascade（纯数据零 Qt）
│   ├── box.py           三段槽盒模型：Rect/Row/RowLattice/panel_half_size（纯数据零 Qt）
│   └── menu/            菜单黑盒（结构→状态机→绘制→视图逐步拆分，详见 §3.3）
│       ├── ports.py        C0 三端口：MenuInput/TextMeasurer/MenuIntent（运行时零 Qt）
│       ├── model.py        C2 结构模型：MenuKind/MenuNode/MenuModel/BACK_LABEL（零 Qt）
│       ├── controller.py   C4 交互/动画状态机：MenuController/MenuGeometry + 开合常量（零 Qt）
│       ├── icons.py        C8 可选图标主题 IconTheme/ICON_THEME（零 Qt，默认不启用）
│       ├── menu_paint.py   C5 绘制层：按盒模型+样式级联走 gfx 三件套（QtGui，无 QtWidgets）
│       ├── view.py         C6 Qt 薄视图 SlimeMenu（边界打包/委托，唯一碰 QFont/QPainter 处）
│       ├── builder.py      主体「设置」子菜单构建 + 文字主题纯逻辑（阶段四自顶层归位；零 Qt、零内部运行时导入，与 slime/script_host.py 对称）
│       └── __init__.py     菜单黑盒统一 re-export 面
├── physics.py           无 QWidget 依赖的数学工具：spring / angle_diff / lerp_angle / clamp（smooth_path 几何在 gfx.smooth；阶段六起 physics 不再 re-export）
├── boundary.py          ScreenBoundary：屏幕圆角矩形约束（纯几何，可单测）+ side→眼睛偏移表
├── particles.py         ParticleSystem：发射/更新/绘制
├── shapes/              身体轮廓构造包（v0.1.15 从单文件 shapes.py 拆出）
│   ├── geometry.py      纯几何工具（外切线/超椭圆圆角/多边形/水滴几何/射线求交）
│   ├── deform.py        8 种形变函数 + 显式 DEFORM_PIPELINE 形变管线
│   ├── boolean.py       布尔并集引擎 + 点列去重（prim_circle/rect 已下沉 gfx.primitives，此处 re-export）
│   ├── path.py          路径构建入口 build_body_path 等 + 帧缓存管理
│   └── __init__.py      全量 re-export，`from slime.shapes import xxx` 兼容面不变
├── interaction.py       膜交互：出入迟滞/凹陷顶出/wake/涟漪/粒子（不再直接依赖 shapes）
├── eye.py               眼睛基准平滑/最终位置钳制/状态目标（依赖 shapes、boundary）
├── renderer.py          绘制门面（薄 re-export，外部 from slime.renderer import SlimeRenderer 不变）
├── render/              大身体渲染管线包（阶段 B，Layer2；顺序唯一来源见 pipeline.BODY_LAYERS）
│   ├── layer.py         RenderLayer 协议：name/enabled(ctx)/paint(p,ctx)
│   ├── pipeline.py      BODY_LAYERS 显式有序列表（DEV §10.2 唯一真相）+ paint_body_layers
│   ├── compositor.py    SlimeRenderer 薄合成器：内部画布生命周期+跑管线+最近邻 blit
│   ├── gradient.py      形状感知渐变共享件（自旧 renderer._shape_gradient 迁入）
│   ├── edge_curvature.py 边缘曲率估计共享件（自 _estimate_edge_curvature 迁入）
│   ├── overlay.py       blit 后屏幕分辨率面板叠加宿主（C7：按优先级轮询 OverlayParticipant 自绘，不写死 form/menu 分支）
│   └── layers/          各视觉层（层间禁横向依赖，护栏看守）：glow/background_refraction/
│                        body/refraction/glass_edge/specular/cursor_mirror/ripples/particles/face
├── vision/              视觉采样/折射子系统（阶段三归并，Layer2）：抓屏 → 系统光标 → 球面折射 → 本帧缓存协调
│   ├── capture.py       ScreenCapture：降频抓屏（affinity/opacity），供真背景折射/录屏（QtGui only，不用 QtWidgets）
│   ├── cursor_capture.py Windows 系统光标图案抓取（GetIconInfo 原生位图 + 句柄缓存；非 Windows 的 get_system_cursor 返回 None）
│   ├── lens.py          球面透镜扭曲（numpy 径向重映射，按实时轮廓适配形状）+ 边缘表帧缓存 begin/end_edge_table_cache
│   ├── frame_sources.py 协调入口：prepare_background/fetch_cursor_pixmap/end_frame_caches
│   └── __init__.py      统一导出 ScreenCapture/get_system_cursor/distort/边缘表缓存/三个帧来源函数
├── menu.py              菜单门面（C6 起仅 re-export slime.ui.menu.view.SlimeMenu，禁止回流逻辑）
├── containers/          ctx 状态容器（阶段4，Layer0）：frame_cache/eye_state/membrane_state/intent_fields/kinematic_state + compat.LegacyFields 兼容委托；menu_snapshot.py 菜单/表单打开前运动状态快照 capture/apply/clear（阶段四归位，单一7字段表）
├── panels/              面板子系统（Layer0）
│   ├── panel_protocol.py    PanelProtocol 面板几何协议 + OverlayParticipant 叠加层自绘协议（C7）
│   ├── panel_base.py        PanelBase：两面板共享几何（display_size/screen_offset/shape_center/eye_position，阶段2.4；CLOSE_EPSILON 唯一源）
│   ├── form_view.py         FormView：球内表单/可编辑表格视图（与 SlimeMenu 实现同一面板协议；阶段四自顶层归位）
│   └── form_controller.py   FormController：表单生命周期/复用 QLineEdit/跨线程同步/原生兜底对话框
├── states.py            状态常量 + 每状态 update 函数 + STATE_UPDATERS 分发表 + 用户意图迁移入口（阶段2.3）
├── demo.py              脚本化演示控制器（表情/触手/哑铃/多边形序列自动播放）
├── wander.py            自主漫游控制器（IDLE→FLY→STICK 循环 + 动效意图）
├── input_router.py      输入路由（Layer2）：鼠标按下/移动/松手的判定 + 状态迁移（hit_body 命中与异常限流、MouseVelocityTracker 速度采样、route_press/move/release）；Qt 事件壳与窗口/涟漪/粒子副作用留主窗口
├── script_host.py       脚本宿主 UI 协调层（Layer2）：「脚本」子菜单构建 + 缺依赖 pip 安装状态机；包内唯一 import slime.script 的模块（引擎能力经 ctx.script_mgr 鸭子调用，不持 QObject 信号）
├── autostart/           自启动子系统（Layer2，详见 §17.12 / §17.13）
│   ├── state.py         _autostart.json 勾选状态：原子写 / 损坏备份重建
│   ├── menu.py          「设置 → 开机自启动」子页组装（零 Qt；本体段 + 脚本段）
│   ├── host.py          AutostartHost：QTimer 延迟调度 / 手动启停 / 退出收尾（唯一碰 Qt 处）
│   ├── boot.py          SystemBootManager：本体 HKCU Run 登录项读写（零 Qt、假注册表可测）
│   └── __init__.py      统一导出 AutostartHost / AutostartStateStore / SystemBootManager
└── script/              用户脚本系统总成（详见 §17）
    ├── __init__.py      包导出
    ├── manager.py       ScriptManager：扫描/加载/调用/熔断/菜单数据总调度
    ├── autostart_decl.py 自启动声明解析：TOML 表 → 规格 + 入口种类（零 Qt、零内部依赖）
    ├── id_allocator.py  20000~40000 设置编号段：分配/弹性扩容/回收/损坏自愈
    ├── config_store.py  每脚本一个 JSON 的配置读写与限流落盘
    ├── registry.py      独立于核心 SETTINGS 的 SCRIPT_SETTINGS 注册表
    ├── SCRIPT_GUIDE.md  面向脚本作者的开发指南（§12 为自启动注册细则）
    ├── scripts/         用户脚本目录（每子目录一个脚本包）
    └── script_configs/  运行期配置与编号状态（.gitkeep 占位，JSON 不入库）
```

主窗口只做编排，所有逻辑在包内；模块通过鸭子类型访问 `ctx`（即 SlimeBall 实例）的属性。

---

## 3. 模块依赖层级（必须遵守）

依赖只能从上到下，**禁止反向依赖，禁止同层循环 import**：

```
Layer 0（叶子，零内部依赖；禁止 import QtWidgets）:
  gfx/ 包          ← 通用绘制地基（最底层，只依赖 PySide6 的 QtCore/QtGui，
                     不依赖任何 slime 业务模块；详见 §3.2），所有人都可 import
  config/ 包       ← 集中配置（阶段五去巨型化：config/spec/color/settings_table/query，
                     所有人都可 import；from slime.config import ... 公开面不变）
  physics.py       ← 纯数值数学叶子（spring/angle_diff/lerp_angle/clamp）；smooth_path
                     几何在 gfx.smooth，阶段六起 physics 不再 re-export，消费者直接取 gfx.smooth
  boundary.py
  particles.py
  states.py        ← 只定义常量和 update 函数，仅 import physics
  ui/ 包           ← 通用界面内核（阶段 C）：config/style/box 零 Qt；ui/menu 为菜单
                     黑盒（model/ports/controller/icons 零 Qt，menu_paint/view 只
                     用 QtCore/QtGui）；只向下依赖 gfx/panels，详见 §3.3
  menu.py          ← C6 起为 re-export 门面（只导出 ui.menu.view.SlimeMenu，护栏看守）
  containers/ 包   ← ctx 状态容器（frame_cache/eye_state/membrane_state/intent_fields/
                     kinematic_state/compat）；menu_snapshot 菜单快照 capture/apply/clear
                     阶段四自顶层归入
  panels/ 包       ← 面板子系统：panel_protocol/panel_base/form_controller，以及 form_view
                     球内表单视图（阶段四自顶层归入；向下依赖 gfx/panel_base）
  （menu_builder 阶段四归入 ui/menu/builder.py，随 ui/ 包为 Layer0；零 Qt、零内部运行时导入）

Layer 1（依赖 Layer 0）:
  shapes/ 包       → physics, states（geometry/deform/boolean/path 包内互引，
                     __init__ 统一 re-export，对外仍按一个 Layer1 单元看待）

Layer 2（依赖 Layer 0-1）:
  vision/ 包       → behavior.body.path（阶段三归并，Layer2）：capture / cursor_capture
                     本身是零内部依赖叶子（cursor_capture 仅 Windows 抓取、其余平台
                     get_system_cursor 返回 None）；lens 依赖 behavior.body.path 采样
                     轮廓做折射与边缘表；frame_sources 是协调入口，串 capture /
                     cursor_capture / lens 与本帧三级缓存
  interaction.py   → physics, states（眼睛拆到 eye.py 后不再直接依赖 shapes）
  eye.py           → states, shapes, boundary（眼睛基准/钳制，v0.1.15 从 interaction 拆出）
  renderer.py      → 薄门面，re-export render.compositor.SlimeRenderer（外部入口不变）
  render/ 包       → states/shapes/vision/gfx（Layer2，阶段 B）：layer 协议 + pipeline
                     编排 + compositor 合成 + gradient/edge_curvature 共享件 + overlay
                     面板叠加 + layers/ 各视觉层；layers 之间禁横向依赖、禁反向依赖
                     pipeline/compositor（test_render_layers_no_cross_or_back_imports 看守）
  demo.py          → states（脚本化演示控制器，写意图字段）
  wander.py        → states, physics（漫游控制器：IDLE→FLY→STICK 循环 + 动效意图）
  input_router.py  → states, physics, behavior.body.path（鼠标事件判定 + 状态迁移：
                     hit_body 命中与异常限流、MouseVelocityTracker 速度采样、
                     route_press/route_move/route_release；不持 ctx、不持运动状态，
                     迁移统一走 states 入口；Qt 事件壳与 move/涟漪/粒子副作用留
                     slime_ball；_hit_body 在主窗口保留一行薄壳供 FormController
                     经 ctx 调用，panels 为 Layer0 不反向依赖本模块）
  script_host.py   → script.installer（脚本宿主 UI 协调层：脚本子菜单构建 + 缺依赖
                     pip 安装状态机；包内唯一 import slime.script 的模块，引擎能力
                     一律经 ctx.script_mgr 鸭子调用；不持 QObject 信号、不长期持有
                     ctx，根菜单整刷经构造期注入的 build_root_items 回调）
  script/          → config（registry 构造 SettingSpec；manager/id_allocator/
                     config_store 不依赖任何渲染/物理模块，仅由 slime_ball 在
                     运行时传入 ctx 反向调用，详见 §17）
  autostart/       → PySide6.QtCore + 包内 state/menu/host/boot（Layer2：自启动调度、
                     设置子页、本体 HKCU Run 注册；不 import slime.script，引擎能力
                     经 ctx.script_mgr 鸭子调用；不持 QObject 信号、不长期持有 ctx）

Layer 3（编排层，唯一 import 所有模块；不再直接 import slime.script，脚本交互经
Layer2 的 script_host 与 ctx.script_mgr 完成）:
  slime_ball.py    → 全部
```

### 3.1 依赖规则

1. **包内任何模块不许 import slime_ball**（会循环）。需要主窗口能力时通过 `ctx` 参数访问。
2. **states.py 不 import shapes/renderer/interaction/eye**。状态函数只读写 ctx 上的物理字段，不构造几何、不绘制。states.py 只依赖 physics.spring（v0.1.15 起直接 `from .physics import spring`，不再经 `ctx._spring()` 转发）；它调用的主窗口方法只有 `ctx.stick_at()`。
3. **菜单/表单只依赖 Layer0**（panels.panel_base、menu_snapshot、gfx、ui 内核），
   不依赖 shapes/renderer/interaction 等上层；它们通过 ctx 读状态、通过 cfg 读参数，自己管布局与绘制。
   菜单实现自 C6 起全部在 `slime/ui/menu/`（slime/menu.py 只是门面）；gfx 是比它们更底的纯绘制
   地基，面板文字/图元一律复用 gfx，不各自手写 QPen/文字路径/图标几何。
4. **eye.py 可在顶层 import shapes/boundary**（二者均不反向依赖 eye，无循环风险）。
   renderer.py 可在顶层 import states/shapes/lens（均不反向依赖 renderer）；interaction.py
   只依赖 physics/states，不再直接依赖 shapes（轮廓钳制已随眼睛逻辑一起拆到 eye.py）。
   以后新增跨层引用遵循同样原则：被引用方不反向依赖时可顶层 import，否则 lazy。
5. **shapes 包内部**（geometry/deform/boolean/path）同层互引允许，但不得 import
   renderer/interaction/menu/eye；整个 shapes 包对外仍是 Layer1。
6. **新增模块时先确定它在哪一层**，只能依赖比它低的层。

### 3.2 gfx 通用绘制地基（Layer0 最底，F1-F8 建立）
`slime/gfx/` 沉淀横切一切的「无状态绘制原语」，大身体、菜单、粒子、眼睛、未来
表情动效、史莱姆会话都复用它，避免同一套 QPainterPath/QPen/文字路径在各处重抄。
- **无状态、显式依赖**：gfx 函数不读 ctx/config、不做动画时钟、无可变状态，
  一切几何/颜色/字体由参数显式传入；返回 QPainterPath/QColor/QPen 等纯绘制对象。
- **依赖铁律（架构护栏 `test_gfx_is_layer0_pure_qt` 看守，变异可红）**：
  gfx 只许 import `PySide6.QtCore`/`PySide6.QtGui`（QRectF/QPointF/Qt 枚举在
  QtCore，QPainterPath/QColor/QPen/QFont 在 QtGui），**禁止 QtWidgets、禁止
  import gfx 之外的任何 `slime.*`**；gfx 子模块之间互引允许。
- **子模块与加原语/图元的方法**：
  - 新「零 ctx 路径形状」→ `primitives.py`（离散 lineTo，兼顾布尔并集与像素风）；
  - 新「点列→平滑路径」→ `smooth.py`；新「文字排版路径」→ `text_path.py`；
  - 颜色/笔刷样板 → `pen.py`；多层叠加惯用法 → `paint_kit.py`；
  - **具名语义图元**（对勾/箭头/迷你史莱姆等界面图标）→ `glyphs.py`：在原语上
    实现一个 `glyph_xxx(rect, **params)`，保证非空且包围盒落在 `rect` 内，
    再登记进 `GLYPHS` 注册表，并在 `test_gfx.py` 加非空/包围盒断言。
- **搬+委托**：历史散落在 physics/shapes/menu/form/renderer 的同名能力，权威实现
  收进 gfx，原位只留 re-export 或薄委托，公共名与外部 import 保持不变。

### 3.3 ui 通用界面内核与菜单黑盒（阶段 C，C0–C10 建立）
`slime/ui/` 沉淀横切一切面板（菜单、form_view、未来史莱姆会话/表情）的界面内核，
是后续模块照抄的重构范本（另见 `docs/REFACTOR_范本_菜单模块.md`）。分两层：

- **通用层 `slime/ui/`（config/style/box）**：零 Qt 纯数据，form 与会话面板都可复用；
  **禁止反向依赖 `ui/menu/`**（`test_ui_generic_layer_independent_of_menu` 看守）。
  - `config.py`：联邦配置切片，身份=点分字段路径 `ui.layout.*`/`ui.theme.*`（不发数字
    编号），字段下一物理行必须是 `#` 注释，钳位写 `__post_init__`，to/from_dict 键为
    字段名；切片零 Qt、不写 SettingSpec，SETTINGS 条数与顶层 dataclass 双写由护栏锁定。
  - `style.py`：五层级联（defaults < parent < theme.normal < theme.伪状态 < inline），
    伪状态回退 normal、结果独立；菜单规则表 `menu_item_cascade(UITheme)` 给**满额**
    样式，开合淡入 alpha 只在绘制层乘。
  - `box.py`：三段槽（leading/文字/trailing）盒模型，全程内部坐标、绘制统一乘 S，
    命中与绘制共用同一行矩形来源。
- **菜单黑盒 `slime/ui/menu/`**：按「端口→结构→状态机→绘制→视图」单向依赖：
  - `ports.py`（C0）：唯一允许碰宿主 `_cursor_pos`/跨模块只读值的适配点 MenuInput、
    文字测量端口 TextMeasurer、输出意图 MenuIntent（C4 起发射）；
  - `model.py`（C2）：MenuKind/MenuNode/MenuModel 节点树/页面栈/导航，零 Qt；
  - `controller.py`（C4）：开合/尺寸缓动吸附/悬停阈值/点击分发状态机，零 Qt，
    常量集中此文件（绘制门 DRAW_MIN_OPEN=0.01 与 panels 的 CLOSE_EPSILON=0.001
    语义不同、禁止合并）；盒内导航走 model、叶子命令仍走注入 callable；
  - `icons.py`（C8）：**可选且默认不启用**的图标主题，图元只按名引用 gfx.glyphs
    （返回=arrow_left、子菜单尾=chevron、class_='demo'=slime），SlimeMenu.icon_theme
    默认 None、不进 SETTINGS；注入即出图标，默认外观零变更；
  - `menu_paint.py`（C5）：唯一绘制处，按行槽+级联表走 gfx 三件套并画主题图元；
  - `view.py`（C6）：Qt 薄视图 SlimeMenu，只在边界打包 ctx、惰性缓存 QFont、委托
    上述内核并实现 OverlayParticipant 自绘；`slime/menu.py` 仅为 re-export 门面
    （`test_slime_menu_module_is_reexport_facade` 禁止逻辑回流）。
- **叠加层宿主化（C7）**：`render/overlay.py` 不写死 `if form else menu`，只按优先级
  轮询 `OverlayParticipant.overlay_active/overlay_paint`（协议在 panels.panel_protocol），
  新面板实现协议并登记即可（`test_overlay_is_host_not_type_branch` 看守）。
- **零 Qt 清单**：config/style/box 与 menu 的 model/ports/controller/icons 运行时
  零 PySide6（TYPE_CHECKING 注解除外，`test_ui_menu_core_modules_zero_qt` 看守），
  可脱离 QApplication 纯逻辑单测；其余 ui 模块只用 QtCore/QtGui、禁 QtWidgets。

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
7.1. `script_mgr.update_brains(ctx, dt)`（若存在启用中的用户 brain）：在核心
     brain **之后**执行，用户脚本写入的意图字段可覆盖核心 brain（多 brain 并行
     时按菜单名字典序、后者覆盖同名字段）；连续失败 5 次熔断（见 §17）
8. `interaction.compute_membrane(ctx)`：算膜变形/瞳孔目标 `_t*`（IDLE/DRAG/MENU 三态有膜交互）
9. `interaction.update_eye_base(ctx)`：平滑眼睛基准位置+旋转
10. `_smooth_springs()`：px/py 弹簧 → **finalize_eyes（眼睛最终位置+钳制）** → deform 弹簧 → deform_angle 插值
11. `update_wake / update_ripples / check_membrane_crossing / emit_interaction_particles`
12. `particles.update(dt_scale)`
13. `begin_body_path_cache / begin_edge_table_cache`：物理完成后缓存本帧 body path 和边缘表
14. `_prepare_background()`：从 ScreenCapture 缓存裁剪球后屏幕区域 → lens.distort 透镜扭曲
`paintEvent()` 渲染顺序（内部画布）：glow → bg_refraction(若有帧) → body(平涂+渐变) → refraction → glass_edge → specular → cursor_mirror → ripples → particles → eyes；渲染结束由 frame_sources.end_frame_caches 释放 body path/edge table/grad dist 三级缓存（paintEvent finally 无条件调用，含异常路径）。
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

所有模块通过 `ctx.xxx` 鸭子类型访问主窗口。

> **写者/读者关系为自动产出（v0.1.19 阶段 3.2，不再手工维护）**：权威的
> 「字段 → 外部写者 / 外部读者」表由 `tools/ctx_contract.py` 从 AST 静态生成到
> `docs/ctx_contract.md`（运行 `python tools/ctx_contract.py --write
> docs/ctx_contract.md` 刷新；`--check` 与 test_architecture 的幽灵字段护栏共用
> 同一份扫描逻辑，访问未声明字段即失败）。下方 6.1–6.11 只保留**按子系统的概念分组
> 与字段含义**，便于理解；具体谁写谁读以自动产物为准。渲染层（renderer）原则上
> **只读不写**物理状态。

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
| `script_mgr` | ScriptManager | 用户脚本总调度（§17） |
| `script_cfg` | ScriptConfigStore | 脚本配置存储，脚本内经 `ctx.script_cfg.view(id)` 使用 |
| `autostart` | AutostartHost | 自启动宿主：本体登录项 + 脚本随主程序启动（§17.12 / §17.13） |
| `screen_geo` | QRect | 主屏幕 availableGeometry |

### 6.12 意图字段（brain/demo 写入，渲染/形状读取）

- `expression`：表情字符串，控制 `draw_eyes` 的眼睛形状。已实现：`'normal'`（实心椭圆，默认）、`'squeeze'`（`><` 眯眼）、`'hollow'`（空心椭圆环）；常量在 `render/layers/face.py`（`EXPR_NORMAL/SQUEEZE/HOLLOW`，renderer 门面仍 re-export）。加新表情见 §13.2，未识别值按 normal 处理。
- `poly_sides`：int，主体多边形边数（0=圆，3/4/5/6=正多边形）。`build_circle_path` 按此在圆与多边形间径向插值。
- `poly_morph`：float 0~1，多边形变形混合度（0=纯圆，1=纯多边形）。
- `tentacles`：list[dict]，触手参数列表。每项含 `base_angle`（锚点方向弧度）, `tip_dist`（锚点到圆心距离，内部像素）, `tip_hw`（平顶半宽，内部像素）, `growth`（0~1 伸出进度）。`build_combined_body_path` 将每个 growth>0 的触手生成纯梯形路径，与基底轮廓通过 QPainterPath.united() 布尔并集，生成单一闭合路径（§18.4.5）。方向绕圆心像秒针旋转。
- `desired_vx, desired_vy`：自主移动期望速度，未来 WANDER 状态读取
- `wander_shape`：float 0~1，漫游台型变形量（平滑后），`shapes.build_circle_path` 读取（DEV §18.7.1）
- `wander_dir_x, wander_dir_y`：float，漫游平滑前进方向单位向量，`shapes.build_circle_path` 读取
- `wander_waves`：list[float]，漫游边缘行波相位列表（0=前方，1=后方），`shapes.build_circle_path` 读取

---

## 7. 配置系统（config/ 子包）

阶段五（0.1.27）去巨型化后，配置拆为 `slime/config/` 子包：`config.py`（SlimeConfig dataclass）、`spec.py`（SettingSpec）、`color.py`（QColor 互转）、`settings_table.py`（CAT_* 与 SETTINGS 规格表）、`query.py`（三个 get_* 查询），`__init__.py` 维持公开面。所有可调参数集中在 `SlimeConfig` dataclass，每项有唯一编号和 `SettingSpec` 元数据。**详细参数清单直接看 config/config.py 的字段注释（每个字段都带编号）、规格表看 config/settings_table.py**，本节只讲规则。对外 `from slime.config import ...` 不变。

### 7.1 编号规则

| 编号段 | 分类 | 编号段 | 分类 |
|--------|------|--------|------|
| 1xxx | 窗口/渲染 | 7xxx | 辉光/玻璃 |
| 2xxx | 物理弹簧 | 8xxx | 透镜/倒影/抓屏 |
| 3xxx | 膜交互 | 9xxx | 菜单 |
| 4xxx | 状态阈值 | 10xxx | 颜色 |
| 5xxx | 眼睛 | 11xxx | 形状/几何 |
| 6xxx | 粒子/涟漪 | 12xxx | 内部固定 |

核心设置占用 1xxx~13xxx；**用户脚本设置独立占用 20000~40000**，注册在
`script/registry.py` 的 `SCRIPT_SETTINGS`（与核心 `SETTINGS` 完全隔离），
由 `script/id_allocator.py` 按脚本动态分配连续槽位，详见 §17.5。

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

get_editable_settings(cfg)  # 所有 editable=True 且 visible_if 通过的设置
get_setting_by_id(8009)  # 按编号查 SettingSpec
get_settings_by_category("物理")  # 按分类查
```

### 7.7 颜色约定

- config 中颜色用 `(r, g, b)` 元组（vtype="color"），renderer 里 `QColor(r, g, b, alpha)`。
- 渐变色标（glow_stops/body_stops）用 `(pos, r, g, b, alpha)` 元组。
- 多数颜色字段是 `(r,g,b)` 元组；**particle_colors 是 QColor 元组**，editable=False，不经过 color picker。
- **eye_color 是 QColor 但 editable=True**（SettingSpec 10002）：设置 UI 读写时必须做 QColor↔`(r,g,b,a)` 元组转换，不能直接 setattr 元组。存档同理（见 §13.3）。新增 editable 的颜色字段建议统一用 `(r,g,b,a)` 元组而非 QColor，避免特殊处理。

### 7.8 配置持久化（0.1.34 起）

菜单里改过的标量设置由 `slime/config/persist.py` 落盘到**安装根目录** `user_prefs.json`
（`slime_ball.py` 同级）。放根目录而非 `slime/` 内，是因为更新器只替换 `slime/` 与
`slime_ball.py`，升级 core 不会清掉偏好。

- 白名单 = `SETTINGS` 中 `editable=True` 且 `vtype` 为 `bool/int/float` 的项；字符串项必须在
  `persist._ALLOWED_STR` 里显式列举合法取值（目前 `capture_mode`、
  `capture_fallback_on_unsupported`）。**新增可持久化设置默认就会生效**；新增枚举字符串项要补
  `_ALLOWED_STR`。
- 读取时按 spec 的 `vtype` 校验、按 `vmin/vmax` 钳位；类型不符、未知键、越界、文件损坏/超过
  64KB 一律丢弃该项，不抛异常、不阻断启动。写盘用同目录 `.tmp` + `os.replace` 原子替换。
- 入口：启动时 `SlimeBall.__init__` 仅当 `config is None` 时 `apply_prefs`（显式传 config 的
  测试/嵌入场景不读盘）；菜单回调调 `save_pref`（布尔项可用 `toggle_bool_pref`）。
- 颜色（`vtype="color"`）、元组、QColor 字段**不在**白名单内，仍只在会话内生效。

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

状态迁移统一走 states.py 的入口，鼠标事件只表达「用户意图」、不直接 `self.state=...`：
1. **states.py updater**：状态机内部转换（HANG→FLY/FALL、FLY→STICK/IDLE、FALL→IDLE 等）。
2. **states.py 用户意图入口（v0.1.19 阶段 2.3 收敛 P-7）**：`begin_drag`（按下→DRAG）、
   `open_menu`（右键→MENU，内部抓 MenuSnapshot）、`release_hang`（悬挂松手按速度→FLY/FALL）、
   `release_drag`（拖动松手→IDLE）；鼠标事件只调用这些函数。
3. **stick_at / reset_kinematics / _start_demo**：粘滞、物理复位、演示冻结等既有统一入口。

**例外**：menu.py / FormController 在关闭动画结束时经 `menu_snapshot.apply` 恢复 state
（快照恢复，不是新转换）；`__init__` 的初始 IDLE 是初始化而非迁移。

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
**平顶模式**（`teardrop_tip_width_screen>0`，默认 8px）：A 处是一条垂直于悬挂方向的线段（台型+圆，§18.4.4）：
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

### 9.4 眼睛系统（interaction.py + render/layers/face.py）

分三层：
1. **基准位置/旋转**（`update_eye_base`）：按状态算目标并 lerp 平滑。各状态目标由 `_eye_target_for_state()` 统一计算。
2. **最终位置与逐眼钳制**（`finalize_eyes`，在弹簧平滑后调用）：左右眼独立计算（基准 ± eye_dx 旋转后 + 瞳孔偏移），逐眼用 `_clamp_point_in_path()` 钳制，margin = max(eye_r, eye_r_y)（椭圆长轴一半）。
3. **绘制**（`renderer.draw_eyes`）：只读 `_eye_lx/ly/rx/ry`，按 `ctx.expression` 分发形状（见下）。

STICK 方向表（顺时针正）：left(右,90°) right(左,-90°) top(下,180°) bottom(上,0°) tl(右下,135°) tr(左下,-135°) br(左上,-45°) bl(右上,45°)。
- **注意**：`_eye_rot` 只旋转左右眼的**连线位置**（±eye_dx 矢量），`draw_eyes` 画的眼睛形状本身始终轴对齐、不旋转。因 eye_r=4、eye_r_y=4.4 接近圆形，视觉差异可忽略；若未来眼睛改得更细长，需在 draw_eyes 中加 painter.rotate()。
- **表情形状**（`ctx.expression`，常量在 render/layers/face.py：`EXPR_NORMAL/SQUEEZE/HOLLOW`）：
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
- build_body_path 根据 state 分发到 build_teardrop_path（HANG/RELEASE/FALL）或 build_circle_path（其余，含 MENU 圆角矩形插值）。MENU 形状用 `_rounded_rect_edge`（矩形+超椭圆圆角，§18.4.3）按射线求交，不再用 Lamé 超椭圆。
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
- **显示尺寸缓动（v0.1.13）**：`target_size()` 是当前页「目标尺寸」，随项数/文字宽度突变，不能直接用于显示。`update()` 每帧把 `_disp_hw/_disp_hh` 朝目标按 9018 `menu_size_anim_speed` 指数缓动（剩余<内部 0.15 即吸附），`display_size()` 返回平滑值。**轮廓(shapes)/眼睛/文字/命中(_hit_test)/膜变形(interaction)/屏幕避让一律用 display_size**，只有 update 推进缓动用 target_size；新增显示几何也必须用 display_size，否则页面切换会尺寸跳变。缓动每帧只在 update 推进一次，display_size 只读，避免一帧多次推进使速率不一致。
- **菜单态眼睛定位（v0.1.13 修正）**：`eye_position()` 的菜单目标 Y = `矩形顶边(sy-hh) + 眼睛区高度(item_h×menu_eye_area_ratio) × menu_eye_y_ratio(9008)`，即相对**顶边固定**、在眼睛区内按 9008（0~1，默认 0.5 居中）取位。不能用旧公式 `sy-hh×0.62`：半高 hh 随菜单项数增大，旧公式会把眼睛不断下移、扎进相对顶边固定的首行文字区造成遮挡。文字顶 `draw_text`、命中 `_hit_test` 与眼睛用同一眼睛区口径，改任一必须三处同步。默认数值：眼睛中心距顶边 18.4px、眼睛底 27.2px、首行文字顶 36.8px（间隙约 10px），与项数无关。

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
放大到屏幕后叠加面板文字（表单激活时画表单，否则菜单 menu text）。
**顺序唯一真相源是 `slime/render/pipeline.py` 的 `BODY_LAYERS` 显式有序列表**（阶段 B 起）：
`compositor.SlimeRenderer.render_frame` 只负责内部画布 QPainter 生命周期、遍历
`paint_body_layers`、最近邻 blit 与 `overlay.paint_active_overlay` 面板叠加，不再写死
任何单层调用；paintEvent 只负责屏幕 QPainter 生命周期。**增/删/换一个身体视觉层 =
改 BODY_LAYERS + 换 render/layers/ 下文件，不碰合成器**；改顺序必须同步本图与 BODY_LAYERS。
每层实现 `render/layer.py` 的 RenderLayer 协议（name/enabled(ctx)/paint(p,ctx)），
层间禁横向依赖、禁反向依赖 pipeline/compositor（架构护栏看守）。

### 10.3 clip 规则

- 每个需要限制在身体内的层自己 `setClipPath(build_body_path(ctx))`，不假设外面已经 clip。
- glow/background_refraction/refraction/specular/cursor_mirror clip 到 body path；body 直接 `drawPath(path)` 填充，无需 clip。
- **glass_edge 不 clip**：它是两层描边，外描边一半在身体外侧形成光晕，clip 会把外发光裁掉。
- ripples/particles/face 不 clip（涟漪和粒子可以在身体外，眼睛已被钳制在体内）。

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

### 11.2 states 直接用 physics.spring

states.py 在 v0.1.15 起直接 `from .physics import spring`（states 与 physics 同为 Layer0，方向合法），不再经 slime_ball 的 `ctx._spring()` 转发（该方法已删除）。新状态用弹簧直接调 `spring(cur, vel, target, k, d, ctx.dt_scale)`。

---

## 12. 文件联动规则（加功能改哪些文件）

| 要加的东西 | 必改 | 可能改 |
|------------|------|--------|
| **新状态** | states.py（常量+updater+注册 STATE_UPDATERS） | shapes.py（特殊轮廓）、interaction.py（`_eye_target_for_state` 加眼睛目标）、config.py（阈值） |
| **新视觉层** | render/layers/ 新建一层 + render/pipeline.py 的 BODY_LAYERS 插入顺序 | config.py（参数） |
| **新配置项** | config.py（dataclass 字段 + SettingSpec，编号规则见 §7） | 消费它的模块 |
| **新粒子发射点** | interaction.py 或 states.py（调 emit） | config.py（count/speed/prob） |
| **新菜单项** | slime_ball.py `_init_modules` 里 `menu.add_item` | menu.py（如需新布局能力） |
| **新表情** | renderer.py（加 `EXPR_*` 常量 + `_draw_eye_*` 方法 + `draw_eyes` 分发分支，见 §13.2） | config.py（新参数时）、interaction.py（位置变化时改 `_eye_target_for_state`） |
| **新几何形状** | shapes.py（build_body_path 加分支或新 build_xxx_path） | lens.py（一般自动适配）、renderer.py（渐变自动适配） |
| **改身体颜色/渐变** | config.py（body_fill_color/alpha、body_stops、glow_stops） | 无 |
| **改物理手感** | config.py（2xxx 段） | 无 |
| **改膜交互** | config.py（3xxx 段） | interaction.py（逻辑变更时） |
| **行为树/AI** | 新建 brain.py（实现 update(ctx, dt)），slime_ball.py 赋值 `self.brain` | states.py（加 WANDER 等自主状态） |
| **新用户脚本** | 无需改主程序：在 `slime/script/scripts/` 下建脚本包（pyproject.toml + `__init__.py`，规范见 SCRIPT_GUIDE.md / §17） | 无 |
| **改脚本系统行为** | `slime/script/` 对应模块 + test_script_system.py | slime_ball.py（菜单/挂载点）、menu.py（菜单机制）、SCRIPT_GUIDE.md、CHANGELOG.md |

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
        ctx.expression = "happy"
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
- 持久化：菜单改过的标量项走 §7.8 的 `user_prefs.json`；需要整份 config 存档时再自行
  `dataclasses.asdict(w.cfg)` → JSON，加载后重建 SlimeBall 或逐字段赋值。QColor 不能直接 JSON 序列化，存 (r,g,b,a) 元组；加载时 eye_color 要 `QColor(r,g,b,a)` 还原，particle_colors 要逐元素 `QColor(...)` 还原。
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
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication

app = QApplication([])
from slime_ball import SlimeBall

w = SlimeBall()
w.show()
w.grab()  # offscreen 下 repaint() 不触发 paintEvent，用 grab()/render()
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

## 17. 脚本系统（slime/script/）

用户脚本以「目录包 + `pyproject.toml`」形式扩展悬浮球，面向脚本作者的
规范见 `slime/script/SCRIPT_GUIDE.md`；本节面向维护者讲内部架构。

### 17.1 模块职责

| 模块 | 职责 | 不允许做的事 |
|------|------|--------------|
| `manager.py` | 扫描/解析/动态导入/调用/熔断/菜单数据总调度 | 不持有 ctx（调用时传入）、不碰渲染与物理 |
| `id_allocator.py` | 20000~40000 编号池：分配、弹性扩容、回收合并、损坏自愈 | 不读脚本内容 |
| `config_store.py` | 每脚本一个 JSON：按 local_key 存值、限流落盘、损坏备份 | 不关心编号 |
| `registry.py` | `SCRIPT_SETTINGS` 独立注册表（与核心 `SETTINGS` 隔离）、声明校验 | 不持久化（持久化归 config_store） |
| `message_hub.py` | 本地 HTTP 消息总线：`/msg/<sid>/<ch>` 路由、token、懒启停（见 17.9） | 只绑回环地址；回调须轻量、不碰 Qt |
| `autostart_decl.py` | 解析 `[tool.slimel.script.autostart]`：规整字段、校验类型、按能力选启动/停止入口（见 17.12） | 不执行、不持久化、不碰菜单（调度归 `slime/autostart/`） |

脚本包以 `slimel_script_<id>` 为唯一名经 importlib 动态导入，卸载时从
`sys.modules` 清除整棵模块树。脚本只通过运行时传入的 `ctx`（SlimeBall）
访问主程序，符合 §3 依赖方向（script 包不被任何渲染/物理模块依赖）。

### 17.2 加载与卸载时序

`ScriptManager.load_all(ctx)` 幂等，在 `SlimeBall.__init__` 中、**QTimer
启动之前**执行（保证 on_load/on_enable 钩子期间不插入 tick）：

1. `unload(reclaim_id=False)` 全部现存脚本（保留编号段，配置落盘）；
2. 扫描 `scripts/` 下含 `pyproject.toml` 的一级子目录；
3. 对每个脚本 `load_script`（外层有兜底 try，单脚本任何异常不炸全局）：
   解析元数据 → 校验 settings 声明 → 计算所需槽位 →
   `ensure_capacity` 拿编号 → 注册 SettingSpec → 加载配置 JSON 并用
   default 补全新键 → 依赖检查（支持 `pip名:导入名`）→ importlib 导入 →
   探测生命周期/自定义菜单/消息钩子 → 校验入口（brain 需 update，tool 需 run 或 on_action）→
   注册消息接收通道（hub 懒启动）→
   brain 按 `_meta.enabled` 恢复启用 → 调 `on_load`；
4. 以登记集合 `rebuild` 校正编号表（删除脚本的编号回收、损坏自愈），
   编号变化的脚本重建 Spec；
5. 返回登记 id 列表，slime_ball 随后 `_build_menu()`。

卸载 `unload_script`：注销消息通道（最后一个注销则 hub 停监听）→
停用 brain → `on_disable` → 清 sys.modules →
清注册表 → 卸载配置缓存（JSON 文件保留，回收策略 A）→ 回收编号段。

### 17.3 两类脚本与状态机

- **tool**：菜单点一次执行 `run(ctx)`。异常只记日志、**不熔断**，
  下次点击仍可执行；
- **brain**：启用后在 `_tick` 核心 brain 之后被 `update_brains(ctx,dt)`
  驱动，写意图字段（§6.12）。多 brain 可并行，按菜单名字典序执行，
  后者覆盖同名字意图字段。

ScriptInstance 的可用性状态（v0.1.12 起拆分，勿再混用）：

| 状态 | 含义 | 恢复方式 | 菜单表现 |
|------|------|----------|----------|
| `broken=True` | **加载期硬失败**：元数据非法/缺依赖/导入失败/入口缺失/编号失败 | 修正后「刷新脚本列表」 | `[异常] 名称`，点击只记日志 |
| `tripped=True` | **运行期熔断**：brain 连续失败 5 次（模块本身可用） | 菜单点击该项（走 toggle，清 tripped/fail_count） | `[熔断] 名称（点击重启用）` |
| `enabled=True` | brain 启用中，位于 `active_brains` | toggle | `✓ 名称` |

熔断是运行期状态、不持久化；启用状态持久化在配置 JSON 的 `_meta.enabled`。

### 17.4 菜单集成与页面保持

- 根菜单由 `SlimeBall._root_menu_items()` 构造（设置/脚本/退出），
  结构变化（初始化、刷新脚本列表）走 `_build_menu()`（clear 后重建、回根页面）；
- brain 启停只需刷新条目、不应把用户弹出子菜单：`_toggle_script` 调
  `menu.replace_root()`（按页面栈标题路径恢复到原子菜单）并**返回 True**；
- `SlimeMenu.handle_click` 约定：普通项回调返回 `True` 则菜单保持打开，
  其余（tool 执行、刷新列表、演示/漫游/退出）返回 None 即点击后关闭；
  submenu/back 为菜单内部元组，不触发关闭；
- `get_menu_items()` 每项含 `broken/tripped/enabled/danger/permissions`，
  slime_ball 据此分发回调；声明敏感权限的脚本菜单名追加 `!`。

### 17.5 编号池与弹性扩容（id_allocator.py）

- 池范围 20000~40000，first-fit 低地址优先，状态持久化 `_allocator.json`（原子写）；
- 每脚本一段连续编号，**实际槽位 = max(声明 slot_size, 合法配置项数)**；
- `ensure_capacity(sid, needed)`：未分配→分配；已够→沿用（**只扩不缩**）；
  不足→优先 `_expand_in_place` 吃掉紧邻后方空闲段（base_id 不变），
  后方不连续→回收旧段整体搬迁（base_id 变，manager 用新编号重建 Spec；
  配置按 key 存储，值不丢）；
- 卸载整段回收并与相邻空闲区间合并；`_allocator.json` 损坏时 `rebuild`
  按活跃集合恢复，老脚本尽量保留原 base_id；
- 全局编号不得重复——新增分配/扩容路径都必须保证，相关断言见
  test_script_system.py。

### 17.6 配置存储双轨制（为什么编号动了配置不乱）

- **编号负责菜单/设置寻址**：SettingSpec.id = base_id + 合法项序号；
- **key 负责值持久化**：`script_configs/<id>.json` 按 local_key 存值，
  与编号解耦；`_meta` 存 script_id/base_id/enabled/name/version；
- 脏标记 + 1 秒限流落盘，退出时 `flush_config(force=True)`；
  文件损坏先备份 `.bak` 再重建；新键用 default 补全、老用户值不覆盖；
- 脚本内经 `ctx.script_cfg.view(id)` 拿 `ScriptConfigView` 读写。
- 当前版本无设置 GUI（核心设置同样没有），用户直接编辑 JSON；
  SCRIPT_SETTINGS 的 label/vmin/vmax/step 为未来界面预留。

### 17.7 异常隔离边界

| 失败点 | 行为 |
|--------|------|
| pyproject 解析失败 / id/type/entry/slot_size 非法 | 拒绝该脚本（返回 None），其余照常 |
| permissions/settings 声明不是 TOML 表 | 规整为空并告警，按无权限/无配置项处理 |
| 加载期 broken（模块未导入）被请求启用 | `toggle_brain` 拒绝并返回 False，须先修复后刷新列表 |
| 编号分配失败 | 标 broken 但保留原始 settings 声明；load_all 末尾按最终编号统一重注册 |
| settings 单项非法（键名/vtype） | 跳过该项并告警，不占编号，不影响同脚本其他项 |
| 缺第三方依赖 | 标 broken、记录 missing_deps，不自动安装 |
| 导入/入口异常 | 标 broken，堆栈进日志 |
| on_load/on_enable/on_disable 钩子异常 | `_safe_hook` 捕获，仅告警 |
| tool 运行异常 | 记日志返回 False，不熔断 |
| brain 帧更新异常 | fail_count+1，达 5 次熔断（tripped） |
| load_script 未预期异常 | load_all 兜底捕获，跳过该脚本 |

### 17.8 自定义任务菜单（get_menu / on_action）

一个脚本承载多个任务时，不再只能单击 `run`：脚本实现 `get_menu(ctx)` 返回动作项、
`on_action(ctx, action_id)` 处理动作，主程序把它渲染成 `▤ 名称`，点击压栈进入任务
子页面（复用 `SlimeMenu` 既有页面栈，嵌套深度不限，无需改菜单内核）。

- **入口放宽**：tool 型有 `on_action` 即可无 `run`；brain 仍必须有 `update`。
- **后台执行**：`ScriptManager` 持有 4 线程的 `ThreadPoolExecutor`，
  `invoke_action()` 把 `on_action` 丢进 daemon 线程，脚本只写同步业务、不碰 Qt。
- **线程守卫（AUD2-4 / AUD1-7）**：动作 worker 线程在任务期间被
  `thread_guard.mark_action_worker()` 标记；主线程专属 UI 入口
  （`ctx.set_busy`、`ctx.menu.*` 变更类方法）经 `assert_main_thread` 守卫，
  在动作 worker 线程越线调用抛 `ThreadAccessError`（记 error 日志，消息含入口名
  与 `ctx.call_on_main` 提示）。交给后台回调的 ctx 是 `thread_guard.GuardedCtx`
  透明包装：`menu` 返回受守卫的菜单代理，`request_table`/`request_input`/
  `request_script_menu_refresh` 作为允许的 worker 接缝不拦截。主线程与普通
  其它线程（含 `on_message` 的 HTTP 线程）不打 worker 标记，守卫不误伤。
- **主线程投递**：`SlimeBall.call_on_main(fn)` 在主线程同步执行、后台线程经
  `callOnMain = Signal(object)` 排队到主线程槽 `_run_on_main`（异常隔离只记日志）。
- **防重入**：`ScriptInstance.running_actions` 记录运行中的 action_id；
  `_normalize_actions()` 给运行中项加 `⏳（运行中）` 并置 `enabled=False`，
  重复触发直接忽略。
- **线程安全刷新**：worker 线程不能直接重建 QMenu。`SlimeBall.scriptMenuDirty`
  是 Qt 信号（AutoConnection 跨线程自动排队到主线程），连接到
  `_refresh_menu_keep_page`； worker 经 `ctx.request_script_menu_refresh()` →
  `manager._request_menu_refresh()` → emit，动作开始/结束各触发一次。
- **卸载排空（AUD2-11）**：`unload_script` 在跑 `on_disable` / 自启 stop 钩子前
  先 `_drain_running_actions()` 等该脚本 `running_actions` 清空（超时
  `ACTION_DRAIN_TIMEOUT=5.0s`，告警继续，不卡死主线程；自 worker 线程调用跳过
  等待避免死锁）；`reload_one` 经 `unload_script` 同样排空。
- **禁用项**：`SlimeMenu.handle_click` 对回调为 `None` 的项点击无反应且不关闭。
- `get_menu_items()` 输出 `custom_menu/running`；`SlimeBall._build_script_menu_items`
  对 custom_menu 项生成 `("submenu", _build_action_items(sid))`，动作回调
  `_script_action` 返回 True 停留任务页。

### 17.9 本地消息总线（message_hub.py）

把「外部程序 → 脚本」的 HTTP 收消息能力收敛到主程序一处，替代每个脚本各起服务。

- `MessageHub` 用标准库 `ThreadingHTTPServer`（daemon_threads），只绑 `127.0.0.1`，
  路由 `POST /msg/<script_id>/<channel>`，`X-Report-Token` 鉴权；GET `/health` 探活。
- **懒启动/懒停止**：`register()` 第一个通道时 `start()` listen，`unregister()` 到
  路由表空时 `stop()`；监听失败（端口占用）只 error 日志、返回 False，不影响主程序。
- 脚本在 pyproject `[tool.slimel.script.receive].channels` 声明，`load_script`
  成功后注册闭包（默认参数绑定当前 module，避免延迟绑定），`unload_script` 注销；
  声明通道但无 `on_message` 只告警不阻断。payload 优先 JSON 解析、失败回退文本。
- `load_all` 时 `hub.bind_ctx(ctx)`，HTTP 线程回调时把同一主窗口 ctx 传给 `on_message`，
  因此 `on_message` 必须轻量、线程安全（只做落盘/入队等快操作）。
- 主程序退出 `ScriptManager.shutdown()` 关 hub 与动作线程池（`closeEvent` 调用）。

### 17.10 脚本请求主线程交互（request_table，能力3）

后台动作线程不能直接 `new QWidget`（Qt 禁止后台线程建界面），需要用户在中途核对/
修改一批数据时，走「信号排队到主线程 + Event 阻塞 worker」的同步请求-应答：

- `SlimeBall` 声明 `scriptTablePrompt = Signal(object)`（信号留主窗口），`__init__` 连到
  `FormController.on_table_prompt`（v0.1.19 阶段 1.2 起表单逻辑外迁到 `slime/panels/form_controller.py`）；
  原生兜底对话框类 `ScriptTableDialog`（QDialog+QTableWidget）同置于 form_controller。
- 脚本调 `ctx.request_table(title, columns, rows)`：构造带 `threading.Event` 与
  `result` 的 `SimpleNamespace` 请求对象；若当前已在主线程（测试/直调）就同步执行
  避免自死锁，否则 `emit` 后 `event.wait()` 阻塞 worker。主线程槽 `exec()` 对话框，
  确认时 `read_values()` 按列 kind（str 只读 / int / float 可编辑）转型并校验，
  非法数值 QMessageBox 提示且不关闭；最后无论确认/取消/异常都 `event.set()` 放行。
- 返回约定：确认→编辑后的 `list[dict]`（数值列已转型），取消→`None`。
- 该能力与 17.8 的 `scriptMenuDirty` 同属跨线程范式；无返回值的一次性主线程回调
  直接用 `SlimeBall.call_on_main(fn)`（`callOnMain` 信号 + `_run_on_main` 槽），
  需要请求-应答（取返回值）时复用同一 Signal+Event 模式，不要在 worker 里直接操作控件。

### 17.11 测试

`test_script_system.py` 不依赖 GUI（无 PySide6 时 stub QColor），覆盖
加载注册、tool 执行、brain 周期与熔断、卸载保留、坏元数据容错、
编号扩容/搬迁、声明校验、非表声明容错、加载期 broken 拒绝直接启用、
编号失败保留声明、自定义任务菜单、消息总线等（15 组 112 项），可直接 `python3 test_script_system.py`
运行；新增脚本系统行为时必须在此补回归用例。

回归测试与运行方式：

| 文件 | 覆盖 | 运行 |
|---|---|---|
| `test_architecture.py` | 主体架构护栏（纯静态 AST）：分层方向/禁反向依赖 script/无环/叶子禁 QtWidgets/config 双写/ctx 无幽灵字段/slime_ball 体量上限/包内相对导入 | `python test_architecture.py`（无需 GUI） |
| `test_smoke.py` | 离屏几何/状态机/交互全流程冒烟（模块级脚本，pytest 收集时随导入执行） | `QT_QPA_PLATFORM=offscreen python test_smoke.py` |
| `test_script_system.py` | 脚本系统 15 组 112 项 | `python test_script_system.py` |
| `test_wander.py` | 漫游控制器启停/状态转换/动效/帧率无关/触手缺字段保护/球内表单 | `QT_QPA_PLATFORM=offscreen python test_wander.py` |

一键回归：`bash run_tests.sh`（Windows 为 `run_tests.bat`），依次跑护栏+三套测试并汇总。
`pyproject.toml` 的 `[tool.pytest.ini_options].testpaths` 已含全部四套，
直接 `QT_QPA_PLATFORM=offscreen pytest -v` 可一次性收集。

---

## 17.12 脚本随主程序自启动（v0.1.30 初版 / v0.1.32 修复）

> 用户侧规范（字段表、示例、排查）见 `SCRIPT_GUIDE.md` §12；本节只讲维护者视角
> 的模块分工、时序与状态语义，避免把它重新塞回 `slime_ball.py` 或 `manager.py`。

### 17.12.1 为什么拆成「引擎解析 + 独立宿主」

自启动横跨三件事：**读脚本声明（引擎知识）**、**持久化用户勾选（宿主状态）**、
**在正确时机调脚本（调度）**。三者生命周期不同，全部塞进 `ScriptManager` 会让
引擎承担 UI/定时器职责，塞进主窗口则会让 `slime_ball.py` 继续膨胀。因此拆为：

```
脚本 pyproject.toml
   └─ [tool.slimel.script.autostart]
        │  （加载时）
        ▼
slime/script/autostart_decl.py     纯数据：字段校验 + start_kind/stop_kind
        │  ScriptInstance.autostart
        ▼
ScriptManager.get_autostart_items()  只读数据契约（不碰 Qt/菜单）
        │
        ├──► slime/autostart/menu.py    「设置 → 开机自启动」条目（纯元组）
        └──► slime/autostart/host.py    QTimer 调度 / 启停 / 退出收尾
                 ├─ state.py            _autostart.json（原子写/损坏自愈）
                 └─ ctx.script_mgr.invoke_autostart()  → 动作线程池
```

分层：`slime/autostart/` 为 **Layer2**，只 import QtCore 与包内文件；不 import
`slime.script`（否则违反 §3 的 script 隔离），也不长期持有 ctx。脚本引擎侧只多
一个零依赖叶子 `autostart_decl.py`，`manager.py` 只加注册表/调用薄方法。

### 17.12.2 数据契约（ScriptManager ↔ AutostartHost）

`get_autostart_items()` 每个脚本返回：

| 字段 | 含义 |
|------|------|
| `script_id/name/type` | 身份 |
| `broken/tripped/enabled` | 引擎状态（broken 的也保留条目，菜单显示 `[异常]`） |
| `error` | 声明解析错误（如没有可用启动入口），空串=正常 |
| `default_enabled` | pyproject `enabled`，仅首次登记作默认值 |
| `delay` | 脚本级延迟；None=跟随 `cfg.autostart_delay_seconds` |
| `start_kind/stop_kind` | `hook` / `action` / `entry` / 空串（停止还可为 `hook/action/空`） |
| `action/stop_action` | 实际动作 id（空串表示非 action 入口）；用于运行阶段判断与任务页联动 |
| `has_menu/has_action` | 是否提供 `get_autostart_menu` / `on_autostart_action` |
| `running/running_phase` | 是否有启动/停止任务在跑；`running_phase` 为 `start` / `stop` / 空串（action 入口复用任务动作 id；菜单显示 ⏳，防重复点击） |

`AutostartHost` 只读这个 dict；新增字段须同步 `SCRIPT_GUIDE.md` §12 与
`test_autostart.py`。脚本引擎新增调用入口：

- `invoke_autostart(sid, ctx, "start"|"stop", on_done=None)`：按 kind 提交动作线程池；
  `action` 入口复用**任务动作 id** 作防重入键（任务页与自启不会并发同一
  `on_action`），`hook/entry` 用 `@autostart:start` / `@autostart:stop`；复用
  `_submit_background` 的防重入/异常隔离/首尾刷新；`on_done(ok)` 在动作线程的
  finally 中回调，供宿主准确更新 `_started`（成功才清、失败保留可重试）；
  同一脚本使用 `_lifecycle_locks` 的 RLock 串行 start/stop（action id 不同也不并发），
  任务页的 start/stop 与自启动共用该锁；
- `run_autostart_blocking(sid, ctx, "stop")`：退出链路同步调用（线程池即将关闭，
  不能只提交不等）；
- `invoke_autostart_action(sid, aid, ctx)`：自定义自启菜单动作，与任务动作共用
  `running_actions`，同一 id 两边不并发；
- `get_autostart_menu(sid, ctx)`：规整脚本返回项；无 `on_autostart_action` 时全部
  `enabled=False`（只读展示，避免假按钮）。

### 17.12.3 启动/退出时序

`SlimeBall.__init__`（顺序不可随意调换）：

1. `_init_modules()` 构造 `self.autostart = AutostartHost(cfg, _SCRIPT_CONFIG_DIR)`
   （仅建对象，读 `_autostart.json`，不启动任何东西）；
2. `script_mgr.load_all(ctx=self)`：解析每个脚本的 autostart 声明，写
   `ScriptInstance.autostart`；此时**不启动**，只登记；
3. `_build_menu()`：设置子页首次构建时读取注册表（可能为空）；
4. 启动 `timer`、排入 `capture.start` 之后，`self.autostart.schedule_startup(self)`：
   对每个「已勾选且可用」的脚本各排一个**可取消**的 `QTimer`（脚本级 `delay`
   钳位 0~60 秒）；
5. 到点回调 `_on_timer` 再核对 `_closing`、脚本是否仍可用、以及**用户是否仍在
   延迟窗口内保持勾选**，通过后才提交启动；窗口关闭/脚本重载会取消未到点的
   定时器，并用 `_state_epoch` 使旧完成回调失效。

`closeEvent`：

1. `capture.stop()`；
2. `self.autostart.shutdown(self)`：对本次由自启拉起、且 `stop_kind` 为
   `hook/action` 的脚本同步调用停止入口（`autostart_stop_on_exit=false` 可关）；
3. `script_mgr.flush_config()` → `script_mgr.shutdown()`。

### 17.12.4 状态与菜单语义

- **勾选状态**：`script_configs/_autostart.json`（`{"version":1,"enabled":{sid:bool}}`）。
  单独文件的原因：`load_script` 会用固定 meta 整体覆盖 `_meta`，放脚本配置里每次
  重载都会丢；而自启动是宿主级注册表，生命周期与脚本业务配置不同。
- **优先级**：用户记录 > pyproject `enabled`。用户没点过时才用脚本默认值。
- **`○→✓`**：写 true + 立即提交启动（不用等重启）；**`✓→○`**：写 false，
  若本次是自启拉起的则调停止入口（手动启动的服务不动）。
- **`▶ 本次启动`**：`start_once()`，只把 sid 加进内存 `_started`，不写 JSON；
  下次进程仍按勾选状态。**`■ 停止`**：`stop()`，只停服务、不改勾选。
- `_started` 是**本次进程**集合，不持久化；只有经自启/本次启动拉起的才记账，
  用户在「脚本」任务页手动启动的不混入。
- `unload_script` 在移除模块前会对声明了停止入口（hook/action）的脚本调用一次
  停止，避免「刷新脚本列表」后旧监听继续占端口；**该调用发生在主线程并获取脚本
  生命周期锁**，若启动动作还没结束会等它收尾，停止入口必须可重复调用且尽快返回
  （建议 ≤2 秒），否则刷新 UI 会卡。
- `ScriptMenuHost.reload_scripts()` 与安装依赖后的 `reload_one()` 会调用
  `AutostartHost.reset_after_reload()`：递增 epoch、取消旧定时器、清掉对应
  `_started` 标记，并按勾选状态重新排队；全量刷新用 `skip_no_stop=True`，
  对「有启动、无停止」的脚本**不自动重启**（旧服务无法安全停止，避免双监听）。
- brain 型不参与入口回退：它的启用状态归脚本菜单（`_meta.enabled` 已持久化）；
  brain 若需要启动期动作，实现 `on_autostart` 即可，`start_kind=hook`。

### 17.12.5 线程与异常边界

- `on_autostart` / `on_action` / `run`：动作线程池（daemon），可阻塞 IO、可起服务，
  **禁止创建 QWidget**；
- `on_autostart_stop`：取消勾选时在动作线程池；退出、卸载/刷新脚本时在**主线程**。
  必须快（建议 ≤2s），只做停监听/释放端口；慢回调会卡退出或刷新 UI。
- `get_autostart_menu`：主线程、每次开菜单都调，必须快且无副作用；
- 启动先记账再提交；动作抛异常时 `on_done(False)` 会回滚 `_started`，并写
  `inst.last_error` 与 `[script:sid] 动作 <入口键> 执行异常` 日志；用户可在自启页
  手动重试。停止失败保留 `_started`，菜单继续显示「停止」；
- 声明解析失败只告警 + 自启页 `[自启异常]`，**不**把脚本 `broken`（脚本仍可手动用）。

### 17.12.6 配置与测试

- `14010 autostart_delay_seconds`：全局延迟（0~60，默认 2s），脚本 `delay` 可覆盖；
- `14011 autostart_stop_on_exit`：退出时是否调用停止入口（默认 true）。
- `test_autostart.py`：100 条断言，覆盖声明解析、状态自愈、三种入口、防重入、
  自定义菜单、勾选切换、本次启动、退出收尾、可取消 QTimer、延迟内取消、
  shutdown 后不触发、超大 delay 钳位、start/stop 完成回调与「正在停止」文案；
  `test_architecture.py` 的 `LAYER2` 已登记 `autostart`，`test_slime_ball_line_cap`
  与 `test_ctx_no_ghost_fields` 继续看守主窗口体量与 `ctx.autostart` 接线。

---

## 17.13 本体随系统开机启动（v0.1.32）

> 用户侧说明见 README「开机启动」；§17.12 管的是脚本，本节管的是**主程序自己**。
> 两者在菜单里同属「设置 → 开机自启动」，但状态源、生命周期、失败模式完全不同。

### 17.13.1 为什么是 HKCU Run，而不是启动文件夹 / 计划任务

| 方案 | 权限 | 额外文件 | 缺点 |
|------|------|----------|------|
| **HKCU Run（采用）** | 当前用户，免管理员 | 无 | 不能设工作目录/窗口样式；无内置延迟 |
| 启动文件夹 .lnk | 当前用户 | 需生成 .lnk | 要 COM(IShellLink)，路径/图标维护更重 |
| 启动文件夹 .bat | 当前用户 | 需 .bat | 必闪控制台黑框（除非再套 vbs） |
| 计划任务 | 普通任务可免管理员 | 任务 XML | 企业策略常禁用；对桌面宠物过重 |

桌面宠物只需要「用户登录后出现在桌面」，Run 键是最小实现；卸载 = 删一个值。
真正的「Windows 启动即运行」是 Session 0 服务，看不到用户桌面，**不适用**。

### 17.13.2 状态机与数据源

状态**只读注册表**，不在 `slime-version.json` / 配置文件里另存一份，避免用户
在任务管理器或 regedit 里改过之后菜单显示分叉。

| 状态 | 判定 | 菜单文案 | 点击行为 |
|------|------|----------|----------|
| `unsupported` | 非 win32 或 winreg 不可用 | （当前系统不支持开机启动） | 禁用 |
| `disabled` | 键/值不存在 | ○ 开机启动 Slime（登录后自动运行） | 写入 |
| `enabled` | 值 == 当前应登记命令（大小写不敏感） | ✓ 开机启动 Slime（…） | 删除 |
| `stale` | 值存在但指向别的解释器/脚本；空串；非 REG_SZ | ⚠ 开机启动路径已失效，点此修复 | 重写（修复） |
| `error` | OpenKey/QueryValueEx 抛 OSError | ⚠ 开机启动不可用（详见日志） | 禁用 |

`stale` 是实用分支：项目目录被移动、venv 重建、Python 升级后，旧值仍在，
Windows 登录时会拉起一个不存在的路径（静默失败）。菜单直接给「点此修复」，
不用让用户去 regedit 找。

### 17.13.3 命令行怎么生成

`build_launch_command()` 三种形态：

1. 冻结包（`sys.frozen`）：`[exe]`；
2. 源码 / pip 安装：`[pythonw.exe, <slime_ball.py 绝对路径>]`；
   - 优先同目录的 `pythonw.exe`，避免登录时闪控制台黑框；
   - 用绝对脚本路径而不是 `-m slime_ball`：注册表启动的 cwd 是 System32，
     `-m` 依赖 sys.path；按脚本路径启动时 Python 自动把脚本目录放进
     `sys.path[0]`，与 cwd 无关；
3. 找不到 `slime_ball`：抛 `RuntimeError`，状态转 `error`，不写坏值。

引号统一交给 `subprocess.list2cmdline()`（MS C runtime 规则），不手拼字符串。
`Run` 值只允许一个 `REG_SZ`；重复 enable 覆盖同一值，天然幂等。

### 17.13.4 接线与线程

- `AutostartHost.__init__(cfg, config_dir, boot=None)` 默认构造
  `SystemBootManager()`；`slime_ball.py` 的三行接线**不变**。
- `AutostartHost` 只加三个薄方法：`system_boot_status()` /
  `system_boot_error()` / `toggle_system_boot(ctx)`；后者切换后调
  `_refresh(ctx)` 重建当前菜单页。
- 注册表读写是微秒级同步操作，直接在 UI 线程做；不引入线程池，也不碰 QTimer。
- 失败只写 `logger` 与 `boot.last_error`，不弹窗、不阻断菜单；菜单下次构建
  会按真实状态降级显示。

### 17.13.5 测试与边界

- `test_bootstart.py`（43 条）用内存 `FakeRegistry` 覆盖：命令生成/含空格引号、
  未登记/已登记/stale/脏类型/读写异常/非 Windows、enable·disable 幂等、
  stale 修复、菜单文案与点击、`last_error` 归零；不需要 Windows 机器。
- 32/64 位视图：`KEY_WOW64_64KEY` 强制 64 位视图，避免 32 位 Python 写进
  WOW64 重定向分支。
- 已知未做：任务管理器「启动应用」禁用后 `StartupApproved\Run` 里会有状态位，
  Run 值本身仍在，本版仍显示 ✓；后续若做，需解析 12 字节 REG_BINARY。
- 不做单实例：如果用户同时保留了旧的启动文件夹快捷方式，会起两个悬浮球；
  单实例锁属于独立功能，不在本版范围。

---

## 18. 未来计划：感知-决策-意图-执行架构

计划把自主行为（眼睛交互、漫游、触手）拆成四层，决策层可替换为行为树或 LLM。核心原则：**决策层只往 ctx 写"意图"（纯数据），执行层读意图并做物理平滑**，BT 和 LLM 填同一份意图字段。

### 18.1 模块划分
| 模块 | 层级 | 职责 |
|------|------|------|
| `slime/perception.py` | Layer 0 | 从原始指针/窗口状态派生高级事实写到 ctx：指针悬停身体时长、空闲时长、速度档位、在屏内/外、最近点击节奏。不做决策。 |
| `slime/brain.py` | 插件层（不 import 包内模块，只认 ctx；可 import states 常量） | 行为树宿主 + 未来 LLM 唯一入口。读 perception 事实，写意图。`slime_ball` 持有实例，每帧 `brain.update(ctx, dt)`。 |
| `slime/tentacles.py` | Layer 1（依赖 physics） | 触手段链弹簧物理与目标管理，给 shapes 提供控制点/线段。 |
| `states.py` | Layer 0 | 新增 WANDER 状态，读 `desired_vx/vy` 移动。 |
| `shapes.py` | Layer 1 | `build_body_path` 增加触手分支（切线+圆角，见 §18.4）。 |
| `interaction.py` | Layer 2 | 眼睛系统增加脑控凝视目标与眨眼动画。 |

### 18.2 意图字段（ctx 上的纯数据 schema）
| 字段 | 类型 | 含义 | 消费者 |
|------|------|------|--------|
| `expression` | str | 眼睛形状（已实现 normal/squeeze/hollow） | renderer.draw_eyes |
| `poly_sides` | int | 主体多边形边数，0=圆（已实现） | shapes.build_circle_path |
| `poly_morph` | float | 多边形变形混合 0~1（已实现） | shapes.build_circle_path |
| `tentacles` | list[dict] | 触手参数列表（已实现，见 §18.4.5） | shapes.build_body_path |
| `desired_vx, desired_vy` | float | 自主移动期望速度（屏幕像素/帧） | states.WANDER |
| `gaze_x, gaze_y` | float/None | 凝视目标（内部坐标）；None=默认跟随 | interaction.update_eye_base |
| `tentacle_targets` | list | 触手目标线段列表（未来 tentacles.py 物理层用） | tentacles.py |

LLM 将来输出 JSON 填入这些字段即可驱动，不需要碰执行代码。

### 18.3 tick 顺序（paintEvent 中的插入点）
```
_fetch_cursor_pixmap → _update_mouse_velocity → update_state
→ perception.update(ctx)          # 新增：派生事实
→ brain.update(ctx, dt)           # 已有钩子：写意图
→ compute_membrane → update_eye_base（读 gaze）→ _smooth_springs
→ tentacles.update(ctx, dt)       # 新增：触手物理
→ ... → build_body_path（读 tentacles）→ 渲染
```

### 18.4 通用二维形状超椭圆平滑（核心几何原语）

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
4. **触手复用同一几何**（`_teardrop_geometry` 共享函数，§18.4.5）：水滴画远侧圆弧+帽（单路径替换整个身体），触手将帽插入圆形点列替换近侧弧（单一路径，无内部边缘）。多触手按角度排序插入。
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

### 18.5 待办
- [x] 修复 `build_teardrop_path` 切线角公式：`asin(R/tip)` → `acos(R/tip)`。
- [x] shapes.py 加 `_corner_blend_points`（17.4.1）和 `_rounded_rect_edge`（17.4.3）。
- [x] 提起/水滴改为平顶台型+圆（11005-11007），MENU 改用圆角矩形（9017）。
- [x] shapes.py 加 `smooth_polygon`（17.4.2）+ 多边形身体变形（poly_sides/poly_morph）。
- [x] shapes.py 加 `_insert_tentacle_caps` 台型触手（17.4.5，复用 _teardrop_geometry），build_circle_path 插入点列。
- [x] demo.py 脚本化演示控制器 + 右键菜单「演示」入口。
- [ ] perception.py：指针事实派生。
- [ ] brain.py：轻量 BT 骨架（Selector/Sequence + 黑板 ctx）。
- [x] ~~states.py：WANDER 状态~~。**设计变更**：未新增独立 WANDER 状态，改为 `wander.py`（WanderController）复用 IDLE/FLY/STICK 三态实现自主循环——IDLE 发呆倒计时后随机方向起飞→FLY 定时换航向+巡航速度维持→撞墙 STICK→沿圆角矩形边缘巡逻→计时弹离→FLY。漫游模式下 FLY 不因低速转 IDLE（`wander_active` 守卫）。详见 §18.7。
- [ ] tentacles.py：触手段链弹簧物理（当前 prim_tentacle_path 为即时纯梯形几何，无物理）。
- [ ] interaction.py：凝视目标 + 眨眼请求消费。

### 18.6 demo.py（脚本化演示）

`slime/demo.py` 是 Layer 2 模块，实现 `Demo` 类和 `SEQUENCE` 步骤表。右键菜单「演示」调用 `demo.start(ctx)`，paintEvent 中 `demo.update(ctx, dt)` 在状态机之后、brain 之前执行。

- Demo 启动时强制 IDLE 并清零物理速度（`_freeze`），用户点击身体时 `demo.stop()` 中断并复原所有意图字段。
- 每步是 `(type, params, duration)` 三元组，类型包括 `hold/expr/tentacle/dumbbell/poly/poly_to`（对应 demo.py 的 `_step_*` 方法，dumbbell=两圆+连接长方形的哑铃组合，走 extra_shapes 布尔并集），各类型有独立的生长-保持-收回时间曲线。
- Demo 相当于一个脚本化 brain，只写意图字段（§18.2），不碰物理/渲染。未来 brain.py 可复用同样的字段和接入点。


### 18.7 wander.py（自主漫游）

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

**台型变形（DEV §18.4.4 超椭圆几何）**：前进方向的反方向（后方）`wander_shape_tip_dist`(13012, 默认 1.6)×R 处放一条长 `2×wander_shape_tip_hw`(13013, 默认 0.25→全宽 0.5R) 的平顶线段，两端对圆作外切线（`_outer_tangent`，α=acos(R/d)），端点用 `_corner_blend_points` 超椭圆圆角（ratio=13014, n=13015）。轮廓 = 前方圆弧 + 切线段 + 超椭圆圆角 + 平顶线段 + 超椭圆圆角 + 切线段。复用 `_teardrop_geometry`（smooth_range=0 不平移收窄），shapes.py 新增 `_wander_cap_edge` 对帽折线（T_left→cap_pts→T_right）逐段射线求交，在圆半径与帽交点间按 `wander_shape` 径向 lerp。变形量按速度指数平滑（13016），停止时衰减回 0。

**边缘行波**：每隔 `wander_wave_interval`(13020) 秒从前方（前进方向与边缘交点）发射一个波，两个波峰分别沿顺/逆时针边缘传播，相位 0=前方、1=后方（π 弧度），到后方消失。每波峰为高斯角分布（σ=`wander_wave_width` 13018），振幅包络 sin(π·phase) 淡入淡出，波幅 `wander_wave_amp`(13017)，波速 `wander_wave_speed`(13019, 弧度/秒)。在 build_circle_path 中所有形变（含膜变形）之后沿径向叠加。

**撞墙停顿**：FLY→STICK 瞬间设 `wander_stick_pause`(13021, 默认 0.35s) 倒计时，期间 `_update_stick` 不沿边移动、不重置巡逻计时，让 `stick_at` 触发的 squash 挤压回弹自然播放；停顿结束后才选方向开始巡逻。非漫游 FLY 撞墙不受影响（立即 STICK）。

动效意图字段在 stop() 时清零；DRAG/HANG/MENU 期间变形衰减、已有波继续传播消失、不发射新波。

---

## 19. 变更日志

### v0.1.32（2026-12-09）
合并版：本体 Windows 开机启动 + 自启动审查修复：
- **P0**：延迟窗口内取消勾选不再启动；`shutdown()`/重载取消未到点定时器，
  旧完成回调按脚本 epoch 失效；脚本 `delay` 在解析与宿主双重钳位 0~60 秒。
- **P1**：`invoke_autostart(..., on_done=)` 完成回调才更新 `_started`；启动未结束时
  的停止请求排队到启动完成后再提交；卸载/刷新停止仍在主线程，文档明确要求快速幂等；
  全量刷新 `skip_no_stop=True`，无停止入口的脚本不自动重启。
- **P2**：刷新自启动列表会重扫脚本目录；任务页 stop_action 清自启记账；菜单用
  `running_phase` 显示「正在启动/正在停止」。
- **测试**：`test_autostart.py` 77→100 条，新增延迟取消、shutdown、超大 delay、
  start/stop 排队与完成回调、刷新重扫、无停止入口重载等用例。
- **本体开机启动**：新增 `slime/autostart/boot.py`，写 `HKCU\...\Run` 的
  `Slimel` 值；状态五态、路径失效修复、免管理员；设置页顶部新增本体开关，
  `test_bootstart.py` 43 条断言，回归 19→20 套（详见 §17.13）。

### v0.1.31（2026-12-09）
自启动生命周期审查修复；该分支已并入 v0.1.32，明细见上。

### v0.1.30（2026-12-08）
脚本随主程序自启动（独立 Layer2 子系统，详见 §17.12）：
- **声明**：脚本可选写 `[tool.slimel.script.autostart]`（`enabled/action/stop_action/delay`）；
  不写即完全不参与。`slime/script/autostart_decl.py` 解析并选择
  `on_autostart → action+on_action → run` 入口，停止为
  `on_autostart_stop → stop_action+on_action`；解析失败只告警、不判 broken。
- **调度**：`slime/autostart/host.py` 用逐脚本 `QTimer.singleShot` 延迟拉起（0.1.32 起改为可取消 `QTimer`），
  状态存 `script_configs/_autostart.json`（`state.py` 原子写/损坏自愈）；
  `SlimeBall` 只加三行接线（构造、排调度、closeEvent 先停服务）。
- **菜单**：`设置 → 开机自启动` 逐脚本 `✓/○` 勾选、`▶ 本次启动`（不落盘）、
  `■ 停止`；脚本可用 `get_autostart_menu/on_autostart_action` 追加自有条目，
  无动作时只读置灰。`ui/menu/builder.py` 挂独立子页，不 import 业务模块。
- **配置**：新增 14010 `autostart_delay_seconds`（默认 2s）、14011
  `autostart_stop_on_exit`（默认 true）。
- **测试**：`test_autostart.py` 77 条断言；`run_tests` 18→19 套；
  `test_architecture` 的 `LAYER2` 登记 `autostart`。

### v0.1.18（2026-09-04）
球内可交互表单/表格输入（脚本通用能力，仅依赖 PySide6）：
- **目标**：把跨越脚本原来的系统 QDialog 表格确认框替换为画在史莱姆身体内的
  面板，供所有脚本复用；脚本侧 `ctx.request_table(title, columns, rows)`
  入参/返回契约不变（确认→list[dict]，取消→None），另新增一行式
  `ctx.request_input(title, [(key,label,kind,default?)])`（确认→dict，取消→
  None），kind 支持 `str`(只读)/`int`/`float`/`text`(自由文本，支持中文)。
- **新增 `slime/form_view.py`（FormView，零第三方依赖）**：自包含网格表单视图，
  实现与 SlimeMenu 相同的「面板协议」（open_amount/closing/update/
  display_size/shape_center/eye_position），负责标题+表头+数据行+滚动提示+
  错误行+底栏（同一行左半「✓确认」/右半「✗取消」）的布局、命中分类、滚轮翻行、
  Tab/↑↓ 在可编辑格间跳转（自动滚到可见）、int/float 转型校验（非法内联红字、
  聚焦出错格、不关闭，口径与原 _ScriptTableDialog 一致）。数据区默认最多同时
  显示 7 行，其余滚轮翻并提示「a-b/n」。
- **面板复用圆角矩形变形**：SlimeBall 新增 `active_panel()`（表单打开/关闭
  动画中返回 FormView，否则菜单）；states.py、shapes/path.py、eye.py、
  interaction.py 中原先读 `ctx.menu` 的 MENU 分支统一改读 `active_panel()`，
  表单与菜单共用同一套超椭圆 morph、屏幕避让与眼睛定位，menu.py 零改动。
- **打字输入用真实 QLineEdit 覆盖层**：单个 QLineEdit 复用，聚焦哪个可编辑格
  就定位到该格（每帧随面板缓动跟随），失焦/跳转/确认前把文本提交回模型；
  原生 IME/光标/复制粘贴白拿；eventFilter 处理 Enter 确认、Esc 取消、
  Tab/Backtab/↑↓ 跳格；窗口级 keyPressEvent 作只读表兜底。QLineEdit 是原生
  子控件、不被 lens 折射扭曲，以半透明底+同款字体与自绘面板融合。
- **线程模型不变**：worker 线程经 scriptTablePrompt 信号排队回主线程、阻塞在
  threading.Event；主线程同步调用用 QEventLoop 等价模态。表单是唯一面板时
  （非 MENU 被调）自行存快照进 MENU、关闭动画结束后恢复进入前状态；菜单已开时
  （跨越任务页常见）表单盖在菜单上，关闭后平滑切回仍停留原页的菜单。
- **保留原生兜底**：`ScriptTableDialog`（原 `_ScriptTableDialog`，随阶段 1.2 外迁）不删，新增 15001 `table_in_slime`
  （默认 True），关闭或球内表单异常时回退系统弹窗。
- **新增配置 15001-15006（CAT_FORM「菜单/表单」，双写一致、编号不复用）**：
  15001 table_in_slime(bool) / 15002 form_max_visible_rows(int=7) /
  15003 form_row_height_screen(=26) / 15004 form_grid_alpha /
  15005 form_edit_fill(color) / 15006 form_edit_fill_alpha。
- 验证：35 项 pytest 全绿（test_wander 新增 test_form_view：27 条断言覆盖
  布局/命中/滚动钳制/跳格/转型校验/中文 text/IDLE 与菜单下层两条开关流程）；
  离屏渲染确认 12 行滚动、单行输入、非法值红字与左右底栏。

### v0.1.17（2026-09-03）
脚本缺依赖自动安装（pip 内嵌菜单 + 边缘忙碌波）：
- **交互流程**：脚本因缺第三方库而 broken 时，脚本菜单标签为 `[缺依赖]`
  （其它 broken 为 `[异常]`，维持只记日志）；点击进入「安装依赖」确认页，列出
  缺失包并提供「✓ 是，开始安装 / ✗ 否，返回」；确认后后台用
  `当前解释器 -m pip install` 按脚本 pyproject 的 dependencies 一次性安装，
  pip 输出实时显示在史莱姆菜单内，**不弹 cmd 黑窗**（Windows 用
  CREATE_NO_WINDOW）；安装中该视图只读（无悬停高亮、点击被吞），左键全禁、
  右键=取消安装；结束进入结果页：成功自动重载该脚本（保留编号）并停留 1.5s
  自动返回，仍缺/失败/取消停住给「← 返回」。
- **新增 `slime/script/installer.py`**：`PipInstaller(QObject)` 在 daemon 线程
  跑子进程，信号 `line(str)`/`finished(bool,str)` 经 Qt 自动排队回主线程；
  逐字符按 `\r/\n` 切行、剥 ANSI、去重保序；`pip_requirement()` 去掉
  `pip名:导入名` 后缀并保留版本约束；支持 `--progress-bar on` 尽量抓动态进度
  （管道非 TTY 时 pip 会降级为按包文本行，由边缘波承担"正在运转"反馈）；
  `cancel()` 终止子进程。
- **边缘忙碌波**：`shapes/deform.py` 新增 `_deform_busy_wave`（3 瓣正弦行波
  `sin(瓣数·a−phase)`，屏幕 y 向下故 phase 增=顺时针），注册进 DEFORM_PIPELINE
  末尾（第 9 项），在 path.py 表面波动阶段调用；slime_ball 用强度指数缓入缓出
  （帧率无关）、相位按"瓣数·2π/周期"推进，约 3s 一圈、振幅 3 内部像素。
- **菜单只读模式**：`menu.py` 新增 `busy` 标志与 `goto_page/replace_page/
  pop_page/set_busy`；busy 时 `handle_click` 吞点击、`update` 强制
  hover_index=-1，关闭/复位时清 busy。
- **manager**：`ScriptInstance` 增 `dependencies`（pyproject 原始声明留存）；
  新增 `reload_one(sid,ctx)`（卸载不回收编号→重新导入→重建分配表）；
  `get_menu_items` 输出 missing_deps/dependencies。
- **新增配置 14001-14009**（dataclass 与 SETTINGS 双写一致，编号永不复用）：
  14001 script_install_enabled(bool) / 14002 busy_wave_enabled(bool) /
  14003 busy_wave_amp / 14004 busy_wave_period / 14005 busy_wave_lobes(int) /
  14006 busy_wave_fade / 14007 busy_max_lines(int) / 14008 install_success_hold /
  14009 pip_index_url(str，空=跟随系统默认源)。
- 验证：34 项 pytest 全绿（新增 installer 命令构造/需求解析、忙碌波数学/缓动/
  管线两组用例）；假安装器走通成功/仍缺/失败/取消/关闭入口五条分支；真实
  rfc3986 缺包→pip 安装→重载→run_tool 端到端通过；离屏渲染确认确认页/只读
  忙碌页/结果页与边缘波顺时针起伏。

### v0.1.16（2026-09-03）
菜单文字可读性增强（描边/阴影/加粗/字体族）：
- **问题背景**：菜单文字直接画在实时屏幕折射（lens）上、无底板，浅色/杂乱
  背景上浅蓝字会消失。
- **文字路径化渲染**：`menu.draw_text` 由 `drawText(AlignCenter)` 改为
  `QPainterPath.addText` + `strokePath`/`fillPath`；新增 `_centered_text_path`
  用 `QFontMetrics.tightBoundingRect` 反推基线，保证几何中心与原 AlignCenter
  完全重合（不位移）。渲染顺序：投影 → 描边 → 文字填充。
- **三套可读性机制**（可任意组合，alpha 均乘 open_amount 随开菜单动画淡入）：
  - 描边（默认开）：深色 (20,30,50)、宽 1.5 屏幕像素、RoundJoin 无尖刺；
  - 投影（默认关）：偏移叠一层暗色文字，轻量替代；
  - 加粗 + 字体族：QFont 按 (字号,加粗,族) 签名惰性重建。
- **右键循环切换**：「设置」页新增「文字效果」（描边清晰→柔和阴影→原版无效果
  三主题循环，回调返回 True 保持菜单停留在当前页）与「菜单加粗」开关，标签
  即时显示当前值；细调走 config。
- **新增配置 9019-9028**（dataclass 与 SETTINGS 双写一致，编号永不复用）：
  9019 stroke_enabled(bool) / 9020 stroke_color / 9021 stroke_width_screen /
  9022 stroke_alpha / 9023 shadow_enabled(bool) / 9024 shadow_color /
  9025 shadow_offset_screen / 9026 shadow_alpha / 9027 font_bold(bool) /
  9028 font_family(str, editable=False，空串=系统默认)。
- 验证：32 项 pytest 全绿；受控白/深/杂乱背景对比确认原版在亮区消失、描边全
  背景可读；空标签/描边宽 0/全关/空菜单等边界不崩溃。

### v0.1.15（2026-09-03）
按 37 项代码审查清单做模块化/可维护性修复（详见 REFACTOR_NOTES_v0.1.15.md）：
- shapes.py（813 行）拆为 `slime/shapes/` 包：geometry/deform/boolean/path，
  形变管线改为显式 DEFORM_PIPELINE 列表，__init__ 全量 re-export 保向后兼容。
- 三级帧缓存改 try/finally 无条件释放（`_end_frame_caches`），build_body_path
  加 use_cache 参数，_hit_body 显式 use_cache=False。
- 眼睛逻辑抽到 `slime/eye.py`，8 方向 side_map 收敛到 boundary.py。
- 脚本动作池加锁（_actions_lock 双重检查）；states 直接用 physics.spring；
- 字体惰性重建、sys.modules 半初始化清理、全局状态实例化、长按判定改引擎时间、
  类型注解补全（纯函数模块）等共 22 项；P0-1/P1-1/P1-3/P1-6/P1-9 等大重构项
  经评估有意保留并在 REFACTOR_NOTES 写明理由。

### v0.1.13（2026-09-02）
脚本系统两项通用新能力：
- **能力1 自定义任务菜单**：tool 脚本可选 `get_menu(ctx)`/`on_action(ctx,id)`，
  主程序渲染 `▤` 任务子页面；`ScriptManager` 新增 4 线程后台动作池、
  `(sid,aid)` 防重入、运行中置灰标注；`SlimeBall.scriptMenuDirty` 信号跨线程
  安全刷新；tool 有 on_action 可无 run；菜单支持 None 禁用项。
- **能力2 本地消息总线**：新增 `slime/script/message_hub.py`，标准库
  ThreadingHTTPServer 绑回环、token 鉴权、`/msg/<sid>/<ch>` 路由、懒启停；
  脚本以 `[tool.slimel.script.receive].channels` 声明 + `on_message` 接收。
- 依赖检查支持 `pip名:导入名`（pycryptodome:Crypto）；退出时 shutdown 线程池与总线。
- 测试：test_script_system 增至 15 组 99 项（新增自定义菜单、消息总线两组回归），
  pytest 32 项、smoke/wander 全绿；文档同步 CHANGELOG/README/SCRIPT_GUIDE/DEV。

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
- **文档补全**：DEV.md §2 目录结构补入 demo.py / wander.py；§6.12 意图字段表补入 wander_shape / wander_dir_x / wander_dir_y / wander_waves；§18.5 WANDER 状态标记为已实现（复用 IDLE/FLY/STICK 三态方案，非独立状态）；变更日志测试数量从 68 修正为 63。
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
- **漫游台型变形**：移动时后方拉平为台型（平顶线段+外切线+超椭圆圆角），复用 `_teardrop_geometry`/`_corner_blend_points`（DEV §18.4.4）；shapes.py 新增 `_wander_cap_edge` 射线求交，按 wander_shape 径向混合。配置 13011-13016。
- **漫游边缘行波**：从前方发射、沿两侧边缘传播到后方消失的高斯波峰，sin 包络淡入淡出。配置 13017-13020。
- **撞墙停顿过渡**：漫游 FLY 撞墙后停顿 wander_stick_pause(13021) 秒再沿边巡逻，让挤压回弹播放。
- **菜单状态恢复修复**：`_toggle_wander` 不再清空 `_menu_snapshot`/强制 IDLE，改为调 `menu.close()` 走正常关闭动画恢复开菜单前状态（STICK/IDLE/FLY）。
- **演示序列**：原 blink 眨眼步骤改为 `expr: squeeze`（对角眯眼）；彻底移除 blink_phase 字段及渲染逻辑（slime_ball/demo/renderer 三处），防止误判。
- **代码质量**：config 显式标注 7001 空号；11005 vtype int→float（与 dataclass float 字段一致）；9012 menu_screen_edge_margin 投入使用（菜单距屏幕边缘余量）并改为 editable；particles 用颜色索引+预构造 QColor 避免每帧 QColor 拷贝；_init_membrane_state 中 _tdeform/_tangle 移到 _t 字段组。

## §18 字段命名约定（P3-8）

SlimeBall 实例上的字段按以下约定区分「当前真实状态」与「系统每帧重算的目标/缓存」：

- **无前缀**（如 `bx/by/ax/ay/px/py/deform/state`）：当前真实状态值，物理积分的结果，渲染直接读取。
- **`_t` 前缀**（如 `_tpx/_tpy/_tdeform/_tangle`）：目标值（target），由 compute_membrane 等模块每帧计算，弹簧系统向其平滑逼近。
- **`_` 前缀且非 `_t`**（如 `_eye_bx/_body_path_cache/_edge_table_cache/_grad_dist_cache`）：内部缓存或中间态，每帧由系统重建，外部模块不应直接写入。
- **`_prev_` 前缀**（如 `_prev_inside/_prev_state/prev_im/prev_gpos`）：上一帧快照，用于迟滞判定和速度计算。

新增字段时按此约定选择前缀；重构时保持前缀语义不变。
