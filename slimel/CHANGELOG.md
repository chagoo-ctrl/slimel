# Changelog

本文件记录 slimel 项目的所有版本变更。格式遵循 [Keep a Changelog](https://keepachangelog.com/)，
版本号遵循 [Semantic Versioning](https://semver.org/)。

变更类型：
- **Added** — 新增功能
- **Changed** — 现有功能变更
- **Deprecated** — 即将移除的功能
- **Removed** — 已移除的功能
- **Fixed** — Bug 修复
- **Security** — 安全相关修复
- **Refactor** — 代码重构（不影响功能）
- **Docs** — 文档变更
- **Perf** — 性能优化

---

## [0.1.11] - 2026-08-29
### Added
- **新增脚本系统（模块化脚本总成）**：以「目录包 + pyproject.toml」形式扩展悬浮球，脚本放入 `slime/script/scripts/` 即被自动加载，右键「脚本」子菜单调用。
- 新增 `slime/script/` 包：
  - `manager.py`：`ScriptManager` 负责脚本扫描/加载/卸载/调用总调度，支持 `tool`（点击执行一次 `run(ctx)`）与 `brain`（启用后每帧 `update(ctx,dt)`，与 demo/wander 同构）两类脚本。
  - `id_allocator.py`：`SettingIDAllocator` 管理 20000~40000 设置编号池，每脚本默认分配连续 50 个槽位；编号持久化、跨重启稳定，卸载时整段回收并与相邻空闲区间合并（支持损坏自愈 rebuild）。
  - `config_store.py`：`ScriptConfigStore` 每脚本一个 JSON 持久化配置（按 key 存储，编号变化不影响配置值），支持默认值补全、限流落盘、损坏备份、`ScriptConfigView` 便捷访问；卸载保留配置（回收策略 A）。
  - `registry.py`：独立于核心 `SETTINGS` 的 `SCRIPT_SETTINGS` 注册表，脚本配置项编号 = base_id + 序号，key 采用 `script_id.local_key` 命名空间。
- 脚本元数据走标准 `pyproject.toml` 的 `[tool.slimel.script]` 段（id/name/type/entry/settings/permissions/requires_slimel），依赖走标准 `[project].dependencies`；Python 3.11+ 用 tomllib、3.10 回退 tomli。
- 脚本生命周期钩子：可选 `on_load`/`on_enable`/`on_disable`；brain 连续失败 5 次自动熔断停用，可手动重启用。
- 第三方依赖检查：缺失依赖只标记不可用并提示，不崩溃、不自动安装。
- 新增两个示例脚本：`emotion_cycle`（brain：三种表情循环，可配置间隔）、`particle_burst`（tool：球心迸发粒子+涟漪，可配置数量/速度）。
- 新增 `slime/script/SCRIPT_GUIDE.md` 脚本开发指南（规范/字段/ctx 接口/编号说明/模板）。
- 新增 `test_script_system.py`（30 项：加载注册、tool 执行、brain 驱动、熔断、卸载回收、坏元数据/缺依赖容错）。
### Changed
- `slime_ball.py` 集成脚本系统：`_init_modules` 创建 `ScriptManager` 并挂载 `ctx.script_cfg`；菜单构建抽为 `_build_menu()`（支持脚本列表动态重建），根菜单新增「脚本」子菜单（含刷新列表/打开脚本目录）；`_tick()` 在核心 brain 后调用 `update_brains`；`closeEvent` 退出时落盘脚本配置。
- `load_all` 设计为幂等：先卸载现存脚本（保留编号记录）再重扫，`reload_all` 直接复用。
- 版本号同步至 0.1.11（`__init__.py` / `pyproject.toml`）；`pyproject.toml` 显式包含 `slime.script` 子包与脚本数据文件，pytest testpaths 纳入新测试。
### Docs
- README.md：项目结构补入 `script/` 包，扩展章节新增脚本系统说明，测试命令更新。

## [0.1.10] - 2026-08-27
### Added
- 新增 `prim_tentacle_path()`：纯梯形闭合 QPainterPath，支持可选 `base_r`/`base_hw` 自定义底部（demo 用 `base_r=0, base_hw=R` 使底部中点在圆心、底宽=2R）。
- 新增 `prim_circle_path()` / `prim_rect_path()`：圆形/矩形闭合 QPainterPath 原语，用于布尔并集。
- 新增 `_build_extra_paths()`：从 `ctx.extra_shapes` 构造附加形状路径列表（哑铃、耳朵等组合形状）。
- 新增 `_union_paths()`：QPainterPath.united() 布尔并集 + toSubpathPolygons + 取最大子路径 + 手动封闭 + 去重。
- 新增 `_resample_by_angle()`：对并集轮廓按均匀角度射线重采样。
- 新增 `_polygon_area()` / `_dedup_points()` 辅助函数。
- 新增 `build_combined_body_path()`：7 层整合管线（基底混合→笛卡尔变换→布尔并集→角度重采样→表面波动→smooth_path），替代原 `build_circle_path()`。
- 新增意图字段 `extra_shapes`：附加形状列表，与基底+触手一起做布尔并集。
- demo 新增哑铃组合步骤（本体圆+4R处等圆+连接长方形）和三触手步骤。
- SlimeMenu 新增 `add_submenu()` 子菜单支持（页面栈导航，自动追加「← 返回」）。
- 右键菜单整合：「演示」「漫游」收入「设置」子菜单，根菜单为「设置」+「退出」。
### Changed
- **触手构造算法重构**：从「逐个插入帽点列+凸包修补重叠」改为「纯梯形+布尔并集+逐点角度偏移+二次贝塞尔平滑」。united() 天然处理任意数量触手重叠和跨 0/2π。
- **多边形身体改为外切多边形**：本体圆为多边形的内接圆（内切圆=R），多边形在圆外；原先是外接圆=R（多边形缩在圆内）。
- **demo 演示序列重做**：单触手（顺一圈→逆一圈）、双触手（一顺一逆各一圈）、三触手（相隔120°，顺两圈→逆两圈）、哑铃组合（本体圆+距本体4R等圆+长方形长4R宽R）、外切多边形连续变换。触手梯形改为高3R、底2R、顶8px。
- 表面波动（wake/membrane/wander_waves）改为逐点 atan2 角度径向偏移，不再要求轮廓为星形。
- test_wander.py 修复 `FALL`/`MENU` 未导入的 NameError。
### Fixed
- 修复非星形轮廓（哑铃等组合形状）在角度重采样中丢失的问题：原 `_resample_by_angle` 从圆心发射线取最近交点，哑铃外侧圆球在斜方向不可见被切掉。改为逐点计算角度并径向偏移，完整保留并集轮廓。
### Removed
- 移除 `_insert_tentacle_caps()`、`_tentacle_cap_points()`、`_convex_hull()`、`_rotate_hull_to_start()`、`_ray_intersection()`、`build_circle_path()`。
- 移除配置项 2037-2039（v0.1.9.1 失败方案残留），编号留空不复用。
### Docs
- DEV.md §9.7、§17.2、§17.4、§17.4.5、§6.12、§13.4、§18 同步更新。

---

## [0.1.9.1] - 2026-08-26

### Added
- 新增 3 个配置项（2037-2039）：`union_superellipse_r`（超椭圆平滑参数 r）、`union_superellipse_n`（超椭圆指数 n）、`union_smooth_enabled`（启用开关）。
- 新增 `_build_circle_qpath()`：构造离散圆形 QPainterPath（纯 LineTo）。
- 新增 `_build_tentacle_qpath()`：构造单个触手帽闭合 QPainterPath（梯形帽+底部圆弧）。
- 新增 `_extract_path_segments()`：从 QPainterPath 提取所有线段为 numpy 数组。
- 新增 `_sum_superellipse()`：numpy 向量化计算广义超椭圆公式 Σ(r/dⱼ)ⁿ。
- 新增 `_superellipse_union_pts()`：对布尔并集轮廓应用广义超椭圆平滑，返回等值线点列。
- 新增 `_resample_union_by_angle()`：未启用超椭圆平滑时的回退方案（按角度重采样并集路径）。
- DEV.md 新增 §9.7.1「布尔并集与广义超椭圆平滑」详细说明。

### Changed
- **触手构造算法全面重构**：从 v0.1.9 的「角度扫描外包络」改为「布尔并集 + 广义超椭圆平滑」。
  - 圆形 + 所有触手帽用 `QPainterPath.united()` 做布尔并集，天然处理任意数量触手重叠，无内弦空洞。
  - 并集边界分解为线段链 C₁,...,Cₘ，对每个采样角度用广义超椭圆公式 Σⱼ(r/dⱼ)ⁿ=1 二分求外部等值线点。
  - 可扩展性：未来三个触手、耳朵、尾巴等任意突出物，只要能构造 QPainterPath，都能统一合并+平滑输出。
- DEV.md §9.7 触手算法说明同步更新为布尔并集+广义超椭圆方案。

### Removed
- 移除 v0.1.9 的角度扫描外包络算法（`_insert_tentacle_caps` 中的角度→最大半径查找表逻辑）。

### Fixed
- 修复触手重叠时的内弦空洞问题（根本解决，非角度扫描的近似方案）。
- 修复触手帽精细形状（平顶/圆角）在角度扫描算法中被极坐标化丢失的问题。
- 修复漫游 STICK→FLY 脱离时 `_detach()` 中 `cfg` 未定义的 NameError（v0.1.8 重构时漏写 `cfg = self.cfg`）。
- 修复触手旋转时切线交叉导致的放射状不符合预期效果：布尔并集后调用 `QPainterPath.simplified()` 移除自交线段，避免超椭圆距离场等值线在交叉区域向外凸出。
- 修复触手底部圆弧角度计算错误：`_tentacle_cap_points` 原先用 `alpha=acos(R/eff_dist)` 近似切点角度，仅在平顶宽度为 0 时正确；改为直接使用 `_teardrop_geometry` 返回的精确切点角度，并去除 `% 2π` 模运算以保持角度连续性（避免跨越 0 度时底部圆弧画成远侧大弧）。
- 修复 `_extract_path_segments` 中三次贝塞尔曲线（CurveTo）解析错误：原先把控制点当终点、跳过 CurveToDataElement；改为正确解析 CurveToElement(控制点1) + CurveToDataElement(控制点2) + CurveToDataElement(终点)，并用多段直线近似贝塞尔曲线。`united()`/`simplified()` 可能返回含 CurveTo 的路径。
- 增强 `_superellipse_union_pts` 鲁棒性：收缩查找结束后若 lo 仍在外部（sum<1），回退到圆形半径 R×0.5 作为 lo，避免二分查找返回错误结果。
- **触手构造算法回退到 v0.1.8 逐个插入方案**：v0.1.9.1 尝试的「布尔并集 + 广义超椭圆平滑」方案在圆弧区域产生放射状跳变（重复边界线段导致距离场等值线异常），经多轮修复仍无法彻底解决。回退到 v0.1.8 的「逐个插入帽点列替换近侧弧段」方案，该方案在单触手时表现稳定。
- **修复双触手重叠时内部切线被绘制（v0.1.8 遗留问题）**：v0.1.8 逐个插入方案中，当两触手近侧弧重叠时，四条切线中左触手左切线与右触手右切线在圆外交叉，交叉点之后到平顶的切线段落在史莱姆内部被绘制出来。修复：新增 `_convex_hull()`（Andrew's monotone chain 凸包算法）和 `_rotate_hull_to_start()`，当检测到相邻触手重叠时，合并两帽所有点列并计算凸包取外包络，凸包自动移除所有落在内部的切线段和平顶重叠部分。支持连续合并（三个及以上触手重叠时循环合并）。
- 移除布尔并集+超椭圆相关函数：`_build_circle_qpath`、`_build_tentacle_qpath`、`_extract_path_segments`、`_sum_superellipse`、`_superellipse_union_pts`、`_resample_union_by_angle`。shapes.py 移除 numpy 依赖。

---

## [0.1.9] - 2026-08-26

### Added
- 新增 `hang_max_length` 配置项（编号 2036，默认 4.0×R = 两倍直径），HANG 状态下水滴质心偏离锚点的最大距离限制。

### Changed
- 漫游 FLY 撞墙粘滞效果增强：WanderController 在 FLY→STICK 时重设 squash 为撞击压扁量，并在停顿期间冻结 squash，实现"撞墙→明显粘滞压扁→停顿→回弹到巡逻压扁"的视觉流程。
- `_insert_tentacle_caps` 从"逐个插入帽点列"重写为"角度扫描外包络算法"，任意数量触手重叠时自动取联合外包络。

### Fixed
- 修复两个触手角度范围重叠时产生内弦空洞的问题（旧算法 OddEvenFill 下交叉区域变空洞）。

### Docs
- DEV.md §9.7 触手算法说明同步更新为角度扫描外包络算法。

---

## [0.1.8] - 2026-08-26

### Added
- 新增 README.md、requirements.txt、pyproject.toml 标准项目文件。
- 新增 `qcolor_to_tuple()` / `qcolor_from_tuple()` QColor 序列化工具函数。
- 新增 5 个配置项（13022-13026）：`wander_cruise_lerp`、`wander_detach_normal`、`wander_detach_tangent`、`demo_tentacle_tip_hw_screen`、`demo_tentacle_tip_dist_screen`，将魔法数字入配置。
- 新增 `SlimeConfig.__post_init__` 配置值合法性校验。
- 新增 `test_wander.py`（16 组测试）：启停、状态转换、动效意图、帧率无关性、触手缺字段、边界条件等。

### Changed
- `build_circle_path()` God Function 拆分为 8 个独立形变函数（`_deform_wake` / `_deform_wander_shape` / `_deform_stretch` / `_deform_squash` / `_deform_menu_morph` / `_deform_poly` / `_deform_membrane` / `_deform_wander_waves`），每步可单独测试。
- `draw_cursor_mirror()` 提取 `_estimate_edge_curvature()` 辅助函数。
- `finalize_eyes()` / `_shape_gradient()` / `draw_cursor_mirror()` 中函数内 import 提升到模块级。
- interaction.py `from .shapes import build_body_path` 从函数内提升到模块级（无循环依赖）。
- `particle_sizes` / `glow_stops` / `body_stops` 的 vtype 从 "str" 修正为 "tuple"。
- `_hit_body()` 异常处理从 traceback.print_exc() 改为 logging.warning + 5 秒限流。
- capture.py opacity 模式 `processEvents()` 改为 `ExcludeUserInputEvents`，排除用户输入事件。
- FALL 水平钳位缓存进入时的屏幕宽度（`fall_screen_width`），防跨屏 gw 突变。
- `_tentacle_cap_points()` 添加缺字段 KeyError 保护（`.get()` 默认值）。
- wander.py 动效帧率缩放 3 处 bug 修复（方向平滑/变形平滑/行波推进从 `系数*dt*dt_scale` 改为 `系数*dt_scale`，消除 dt² 导致的帧率相关变速）。
- test_smoke.py 添加 pytest 兼容入口。

### Removed
- 删除 shapes.py 末尾未被引用的 `ray_edge_distance()` 和 `edge_curvature()`（renderer 已改用边缘表+内联曲率）。
- 删除 renderer `_draw_eye_squeeze` 中未使用的 `import math as _m`。
- 删除 shapes.py 中不再使用的 `QPointF` import。
- 清理发布包中混入的 `__pycache__/*.pyc`。

### Fixed
- 版本号三重不一致：`__init__.py` 从 0.1.6 同步到 0.1.8。
- DEV.md §2 目录结构补入 demo.py / wander.py。
- DEV.md §6.12 意图字段表补入 wander_shape / wander_dir_x / wander_dir_y / wander_waves。
- DEV.md §17.5 WANDER 状态标记为已实现（复用 IDLE/FLY/STICK 三态方案）。
- 变更日志测试数量从 68 修正为 63。

### Docs
- DEV.md §3.1 interaction.py import 规则更新（模块级 import 安全）。
- DEV.md 新增 v0.1.7 / v0.1.8-reviewfix 变更日志条目。
- shapes.py 添加详细模块级与函数级注释。
- `compute_membrane()` 添加完整文档注释（7 状态分支、迟滞机制、输出字段）。
- `_start_demo()` 添加设计差异注释（与 `_toggle_wander()` 的区别）。

---

## [0.1.7] - 2026-08-25

### Changed
- 中间版本号同步：压缩包命名从 v0.1.6 升级到 v0.1.7，代码内容与 v0.1.6-reviewfix 一致。

---

## [0.1.6-reviewfix] - 2026-08-25

### Added
- 新增 demo.py 脚本化演示控制器（表情/触手/多边形序列自动播放）。
- 新增 wander.py 自主漫游控制器（IDLE→FLY→STICK 循环 + 动效意图）。
- 新增漫游台型变形、漫游边缘行波动效。
- 新增 Liquid Glass 折射与光标倒影。
- 新增右键本体变形菜单（圆角矩形面板）。

### Changed
- 测试增至 63 项。

---

## [0.1.3-demo] - 2026-08-24

### Added
- 初始版本：像素风天蓝色发光水球悬浮球。
- 弹性膜交互、长按悬挂水滴、甩出撞边粘墙、松手下坠弹跳。
- 辉光、身体渐变、玻璃边缘光、镜面高光、涟漪、粒子、眼睛表情。
- 屏幕抓帧与透镜扭曲。

---

[0.1.9]: https://github.com/slimel/slimel/releases/tag/v0.1.9
[0.1.8]: https://github.com/slimel/slimel/releases/tag/v0.1.8
[0.1.7]: https://github.com/slimel/slimel/releases/tag/v0.1.7
[0.1.6]: https://github.com/slimel/slimel/releases/tag/v0.1.6
[0.1.3]: https://github.com/slimel/slimel/releases/tag/v0.1.3
