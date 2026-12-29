# 0.2.1 基线存档（0.1.34）

> 记录时间：2026-12-28（云主机 vm / Linux / Python 3.12 / PySide6 6.11）
> 用途：Phase 1 各任务完成后，与本文对比验证"未回退 + 有提升"。

## 1. 架构护栏

`python3 test_architecture.py` → **18/18 PASS**（分层方向 / 无环 / 禁 QtWidgets / gfx 纯净 / config 双写 / 注解覆盖率 ≥90% / 主窗口体量上限 / ctx 幽灵字段 / 相对导入等）。

## 2. 纯逻辑测试基线

`QT_QPA_PLATFORM=offscreen pytest`（expression / ui_config / ui_style / ui_box / ui_menu_* 9 个文件）→ **63 passed**。

## 3. 已知问题（0.1.34 现状，属 0.2.1 待办）

| 问题 | 表现 | 对应任务 |
|---|---|---|
| QApplication 单例冲突 | `test_gfx.py` / `test_capture.py` / `test_script_host.py` / `test_smoke.py` 模块级建 QApplication，`pytest` 一次性收集报 `destroy the QApplication singleton`，只能逐文件跑 | TEST-1 |
| 抓屏测试平台门控缺失 | `bash run_tests.sh` 在 `test_capture.py` 于 Linux 下 12 项失败（affinity 为 Windows 特性），后续用例未执行 | TEST-2 |
| 脚本式测试 pytest 不可收集 | `test_input_router` / `test_script_host` / `test_config_persist` / `test_update_engine` / `test_update_manifest` / `test_update_encrypted` / `test_runtime_control` / `test_refract_switch` 用 `check()/main()` 风格，`pytest` 收集 0 用例 | TEST-1 |
| 消息总线硬编码 token | `message_hub.py:36` `DEFAULT_TOKEN`（固定字面量） + CORS `*` + PNA `true` | SEC-1 |
| 边缘表每帧重建 | `pointAtPercent` 每帧 720 次 | PERF-1 |

## 4. 性能基线（profile_frames.py，500 帧离屏）

- 墙钟：12.74 ms/帧（含 offscreen `grab()` 合成，**非真机帧率**，仅作相对对比）
- 热点排序：
  - `QPainterPath.pointAtPercent`（`_build_edge_table` 内）：**~4.5 ms/帧**（36 万次 / 500 帧）
  - `_build_edge_table` 循环体：~1.0 ms/帧
  - 光标倒影 `scaled()`：~1.2 ms/帧
  - `render_frame`：~2.8 ms/帧
- 内核微基准：`build_body_path` 0.357 ms/次；`shape_gradient` 0.509 ms/次；`particles.update` ~0 ms/次

## 5. 回退判据

- 架构护栏必须保持 18/18，任何变更不得新增分层/无环/纯净度违规。
- PERF-1 完成后：静止 IDLE 下 `pointAtPercent` 调用应趋近 0，`_build_edge_table` 从 ~5.5ms/帧降至 ~0。

## 6. PERF-1 落地结果（2026-12-28，300 帧离屏）

- `pointAtPercent` 调用：每帧 720 → 平均 168（`_build_edge_table` 300 帧仅重建 70 次，跨帧命中率 77%）。
- `pointAtPercent` tottime：~4.5ms/帧 → ~1.06ms/帧。
- 墙钟 12.74 → 11.89 ms/帧（含 offscreen grab 合成，相对值；真实静止 IDLE 下命中率更高、收益更大）。
- 新增 `test_lens_cache.py` 5 用例：MENU 不可缓存、签名随形变变化、平移不变、跨帧命中、跨帧失效。


## 7. PERF-2 / PERF-3 / DEP-1 落地结果（2026-12-28）

**PERF-2 numpy↔QImage 缓冲复用**
- 结构收益：`lens.distort` 去掉 `frombuffer().copy()` + `np.zeros_like` + 结尾 `.copy()`，
  `shape_gradient` 去掉 `np.zeros` + 结尾 `.copy()`，帧内 numpy 整图拷贝由 ~4 次降到 0 次
  （仅保留必要的 `toImage().convertToFormat()` 一次 Qt 级拷贝）。
- profile 复测：`shape_gradient` 内核微基准 0.509 → 0.512 ms/次（基本持平——该函数瓶颈在
  stops 逐段像素写入，不在缓冲区分配/拷贝；`lens.distort` 在 Linux 抓屏为 None 不触发，
  其正确性由新增 `test_lens_distort.py` 像素断言覆盖）。
- 新增 `test_lens_distort.py` 1 用例：球内填充 / 球外透明的像素正确性。

**PERF-3 光标倒影缩放缓存**
- Linux 离屏无系统光标（`_cursor_pm=None`），该层不触发，profile 无法直接量化；收益主要在
  Windows 真机（光标图案两次 `scaled()` 只在图样刷新或尺寸/blur 变化时重算）。
- 缓存正确性由新增 `test_cursor_mirror.py` 4 用例覆盖（命中复用 / blur 失效 / pm 身份失效）。

**DEP-1 依赖与版本一致性**
- 删除 `requirements.txt`，依赖单一事实源为 `pyproject.toml`；新增 `uv.lock`（32 包解析）。
- UA 由硬编码 `Slimel-Updater/0.1.33` 改为动态读 `slime-version.json`；新增
  `test_update_ua.py` 4 用例。
