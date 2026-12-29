# Slimel v0.2.1 推进计划

> 基线版本：0.1.34（2026-12-14，177 文件 / 26 套回归）
> 目标版本：0.2.1（主干）
> 定位：**安全修复 + 性能基线建立 + 工程化基座**。不做大规模重构，不换语言内核。
> 范围：仅主干工程硬化；表情系统为独立分支（见 §0.3），不并入本版。

---

## 0. 输入与结论摘要

### 0.1 第一件 · 生产级代码标准审核

**已达标的（不动）**：分层架构 AST 护栏、依赖无环、Layer0 禁 Qt、config 双写一致、注解覆盖率 ≥90%、更新链路（SHA-256 / AES-GCM / zip-slip / 主机白名单 / 回滚）、配置白名单校验与原子写。

**差距（本版纳入）**：

| 编号 | 差距 | 严重度 |
|---|---|---|
| SEC-1 | 消息总线硬编码默认 token （固定字面量） + CORS `*` + PNA `true`，本地 CSRF 风险 | 🔴 P0 |
| TEST-1 | 测试体系统一：8 个脚本式测试 `pytest` 收集 0 用例；多文件模块级 QApplication 冲突 | 🔴 P1 |
| TEST-2 | 抓屏测试缺平台门控，Linux 下失败 | 🟡 P2 |
| QA-1 | 无静态类型检查（mypy/pyright） | 🟡 P1 |
| QA-2 | 无 lint/格式化（ruff/black） | 🟡 P1 |
| CI-1 | 无 CI/CD 流水线 | 🟡 P1 |
| DEP-1 | requirements.txt 漂移、无 lock、UA 版本号硬编码 | 🟡 P2 |

### 0.2 第二件 · profiling + 内存缓存优化

**profile 结论（500 帧离屏，cProfile）**：

| 热点 | 每帧 | 说明 |
|---|---|---|
| `QPainterPath.pointAtPercent`（`_build_edge_table` 内） | ~4.5ms | **唯一真瓶颈**：每帧 720 次弧长采样 |
| `_build_edge_table` 循环体 | ~1.0ms | 同上 |
| 光标倒影 `scaled()` 模糊 | ~1.2ms | 帧间可缓存 |
| numpy↔QImage 多次整图拷贝 | 未单独计时 | 纯浪费 |

**结论**：热点不是"换 C"能解决的（`pointAtPercent` 本就是 Qt C++），而是**每帧重算 + 缓冲未复用**。

### 0.3 第三主题 · 表情系统（分支任务，α / β）

> 决策：表情系统**不并入 0.2.1 主干**，作为独立分支开发，做好后再合并回主线。

| 里程碑 | 内容 | 状态 |
|---|---|---|
| **α** | 数据驱动表情运行时：JSON 表情文件格式 + 规则触发引擎 + 扩展渲染层（眼/嘴/眉/腮红）+ 手写 5 个表情验证管线 + 热重载 | 待开工 |
| **β** | 最简表情编辑器：参数面板 + 实时预览 + 存 JSON（可先做成 slime 脚本） | 待开工 |

**开工前需定夺**：
1. 表情范围：仅扩展眼睛，还是连嘴/眉/腮红一起加（后者渲染层工作量更大）；
2. 触发逻辑载体：独立 `ExpressionEngine`（可测、安全、脚本可调），还是复用现有 `brain`。

> 该分支独立于主干推进：α 完成并验证后开 β，二者稳定后合并，届时按新版本号归档。

---

## 1. 分阶段推进

### Phase 0 · 基线锁定（先行）

- **BASE-1** 全量回归基线：确认 `bash run_tests.sh` 逐套通过；记录 Linux 抓屏模块的平台门控问题（留待 TEST-2 处理）。
- **BASE-2** 性能基线存档：`profile_frames.py` 输出 + 真机 `py-spy record -d 30` 采样，各存一份到 `docs/perf/`，作为后续对比基准。

### Phase 1 · P0 必做（安全 + 性能最大 ROI）

**SEC-1 消息总线 token 随机化 + 收紧 CORS**
- 现状：`slime/script/message_hub.py:36` 写死 `DEFAULT_TOKEN`，且 `Access-Control-Allow-Origin: *`。
- 动作：
  1. 去掉硬编码默认 token，改为**每安装随机生成并持久化**（写入安装根目录本地状态，不进 git）。
  2. `Origin` 校验：CORS 从 `*` 收紧为白名单（浏览器扩展来源）或仅在验证 token 后放行，阻断恶意网页向 `127.0.0.1:18923` 投递伪造 Cookie。
- 验收：新增 `test_message_hub` 鉴权用例（错误/缺失 token 返回 403；伪造 Origin 被拒）；旧有回归全绿。

**PERF-1 跨帧边缘表缓存（性能最大 ROI）**
- 现状：`slime/vision/lens.py` `begin_edge_table_cache` 每帧重建 720 点边缘表，静止时与上帧完全相同。
- 动作：加**形状签名**（state + 中心/R + 各变形参数 + 触手等），签名不变则复用跨帧缓存，不重算。
- 验收：复跑 `profile_frames.py`，静止 IDLE 下 `pointAtPercent` 调用趋近 0，`_build_edge_table` 从 ~5.5ms/帧降到 ~0；新增"签名变化才重建"单测。

### Phase 2 · P1 工程化基座

**TEST-1 测试体系统一 + 覆盖率** ✅
- 动作：
  1. 引入 `pytest-qt` 的 session 级 `QApplication` fixture，解决多文件模块级 QApplication 单例冲突。
  2. 把 8 个脚本式测试转成 pytest 可收集（`test_input_router` / `test_script_host` / `test_config_persist` / `test_update_engine` / `test_update_manifest` / `test_update_encrypted` / `test_runtime_control` / `test_refract_switch`）。
  3. 接 `coverage.py`，产出覆盖率报告。
- 实际：pytest-qt 与模块级构造 QWidget 的 smoke/script_host 收集期冲突，最终改用 `QApplication.instance() or QApplication([])` 单例惯用法（conftest 仅设 offscreen）。
- 验收：`pytest -q` 一次性收集并全绿；覆盖率报告可生成。

**TEST-2 平台门控** ✅
- 动作：`test_capture` 加 `@pytest.mark.skipif(sys.platform != "win32")`。
- 验收：Linux 下跳过而非失败，Windows 下仍执行。

**QA-1 静态类型检查** ✅
- 动作：接入 `mypy`（或 pyright），先跑出 baseline，再修到 0 error。
- 验收：CI 中 mypy 0 error（注解覆盖率已有 ≥90% 护栏，本项校验"注解正确性"）。

**QA-2 lint / 格式化** ✅
- 动作：接入 `ruff`（lint + format），修到 0 issue。
- 验收：CI 中 ruff 0 issue；`ruff format --check` 通过。

**CI-1 流水线** ✅
- 动作：建 CI（GitHub Actions / 内部流水线），门禁 = pytest + ruff + mypy + coverage。
- 验收：push/PR 自动跑门禁并阻断不合规提交。

### Phase 3 · P2 收尾 ✅

**PERF-2 numpy↔QImage 缓冲复用** ✅
- 动作：`lens.distort` 与 `shape_gradient` 预分配持久 buffer，去掉每帧 `toImage().convertToFormat()` / `frombuffer().copy()` / `np.zeros_like` / 尾部 `.copy()` 的整图拷贝。
- 实际：改为只读复用 QImage 缓冲做采样源 + 直接写进新 QImage 自持缓冲，去掉 numpy 整图拷贝与结尾脱离拷贝；保留必要的 `toImage().convertToFormat()` 一次 Qt 级拷贝。
- 验收：复跑 profile，对比 Phase 0 基线，帧内整图拷贝次数从 ~4 降到 ~1。

**PERF-3 光标倒影模糊缓存** ✅
- 动作：`cursor_mirror.py` 的两次 `scaled()` 结果按 `(尺寸, blur)` 缓存，鼠标不动时零重算。
- 实际：按（源 QPixmap 身份、目标尺寸、blur）跨帧缓存，抽取纯函数 `_scaled_cursor`。
- 验收：复跑 profile，`scaled` 由 ~1.2ms/帧降到仅参数变化时触发。

**DEP-1 依赖与版本一致性** ✅
- 动作：删除/同步 `requirements.txt`（与 `pyproject.toml` 单一事实源）；引入 lock（`uv.lock` 或 `poetry.lock`）；UA 版本号 `0.1.33` 改为动态读 `slime-version.json`。
- 实际：删除 `requirements.txt`、新增 `uv.lock`、UA 改 `state.core_version` + `UpdateEngine._user_agent` 动态读 `slime-version.json`。
- 验收：依赖声明单源；lock 可复现；UA 随版本自动更新。

---

## 2. 明确延后（不在 0.2.1）

| 编号 | 事项 | 理由 |
|---|---|---|
| PERF-4 | 边缘表直接采样（绕开 `pointAtPercent`，动 `build_body_path` 契约） | 侵入大，0.2.2+ |
| PERF-5 | C / Rust / Cython 内核替换 | 已论证不划算，暂无 CPU 密集 Python 热点 |
| DEP-2 | 引入 OpenCV `remap` | 重依赖，收益 <1ms，不值 |
| REF-1 | 大规模架构/渲染管线重构 | 维持 0.2.1 低风险定位 |

---

## 3. 验收门禁（每阶段完成后统一执行）

1. `bash run_tests.sh` 全绿（含新增护栏/用例）。
2. 对应变更必须有新增测试覆盖（延续项目"护栏防回归"文化）。
3. PERF 类任务必须附 `profile_frames.py` 前后对比。
4. 每完成一个任务更新 `CHANGELOG.md`，禁止攒到最后一次性写。

## 4. 风险与回滚

- **PERF-1 形状签名**：签名字段枚举易漏，导致"形状变了但没重建"的视觉错位。缓解：签名保守——宁可多重建，不可漏字段；加"签名变更"单测兜底。
- **TEST-1 pytest 统一**：8 个脚本式测试转 pytest 时语义不能变，逐文件转 + 逐文件对比 `run_tests.sh` 结果。
- **SEC-1 token 持久化**：老版本升级后无 token 文件，需向后兼容（首次运行生成 + 提示已注册脚本重连）。
