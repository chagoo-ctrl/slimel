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

## [0.2.2] - 2026-12-29（生产级代码审核整改）

> 基线 0.2.1（178 passed / 10 skipped，覆盖率 76%）。本轮完成两轮代码审核全部 P0/P1/P2 项
> （Phase 1：AUD2-1/2/3、AUD1-1；Phase 2：AUD2-4/5/6/7、AUD1-2/4；Phase 3：AUD2-8~13、AUD1-3/5/6/7）。
> 终态门禁：287 passed / 10 skipped，覆盖率 78.09%。

### Fixed
- **表单请求不再挂死线程（AUD2-1）**：`FormController.request_table` 的 worker 线程
  路径原 `req.event.wait()` 无超时，且并发请求会覆盖 `self.req` 导致前一个 event 永不
  set（4 个动作池 worker 被挂死后 `ThreadPoolExecutor` 非 daemon 线程让进程关窗不退出）。
  现在等待有上限（`FORM_WAIT_TIMEOUT=300s`，超时返回 None 并标 `abandoned`）；同一时刻只
  处理一个表单，其余进 FIFO 队列（`MAX_PENDING_FORMS=2`，超限立即失败）；`_resolve_form` /
  `finish_close_if_done` 收尾后自动弹出下一个；新增 `release_all_pending()` 在退出时放行
  在途与排队请求。新增 `test_form_controller_concurrency.py` 6 用例。
- **统一退出收尾（AUD2-2）**：原 `closeEvent` 做 7 件事，而菜单「退出」/ 控制通道 `stop`
  走的 `QApplication.quit → aboutToQuit` 只做 control.stop + guard.release（丢配置、不收
  线程池、不停自启服务）。抽出幂等的 `SlimeBall.shutdown()`，两条退出路径都只调它（顺序：
  放行表单 → capture → update → control → autostart → flush_config → script_mgr → guard）。
  新增 `test_shutdown.py`：两次调用幂等 + 顺序断言 + closeEvent 走统一路径。
- **脚本配置定期落盘（AUD2-3）**：`ScriptConfigStore.set()` 只标脏，`flush(force=False)`
  的"主循环定期调用"全仓无调用点，配置只在 `closeEvent` 落盘。现在 `SlimeBall._frame`
  每帧调 `config_store.flush()`（store 自带 1s 防抖，脏集为空直接返回）。

### Security
- **脚本信任边界显式化（AUD1-1）**：脚本在主进程 `exec_module` 执行、无沙箱，默认改为
  **只加载内置脚本**（`BUILTIN_SCRIPT_IDS = {emotion_cycle, particle_burst}`）；非内置脚本
  一律不导入（不执行任何代码）并登记到 `blocked_scripts`，需在设置里打开
  「允许第三方脚本」（新配置 14012 `allow_third_party_scripts`，默认 False）才加载。
  `ScriptManager(allow_third_party=...)` 由主程序接 `cfg` 传入（直接构造默认 True 保持
  既有测试）。脚本菜单追加「⚠ 第三方脚本已禁用：…」提示行；敏感权限角标从 `!` 改为
  「［高权限］」；`SCRIPT_GUIDE.md` 顶部加信任边界声明。新增 `test_script_trust.py` 5 用例。

### Added
- **主线程投递 + 线程守卫（AUD2-4 / AUD1-7）**：新增纯 stdlib `slime/script/thread_guard.py`
  （`ThreadAccessError` / `assert_main_thread`）。动作线程池 `_job` 入口标记 worker 线程；传给脚本后台回调的
  ctx 包为 `GuardedCtx`——`ctx.menu` 的 12 个变更类方法与 `ctx.set_busy` 在 worker 线程调用会抛
  `ThreadAccessError`（提示改用 `ctx.call_on_main`）而不是跨线程碰 Qt 随机崩溃；
  `request_table/request_input/request_script_menu_refresh` 作为允许接缝不拦。
  `SlimeBall` 新增 `callOnMain` 信号 + `ctx.call_on_main(fn)`（主线程同步执行、后台线程信号排队，回调异常只记日志）。
  `SCRIPT_GUIDE.md` 新增 §6.3 线程模型，`DEV.md` §17.8/17.10 同步。新增 `test_thread_guard.py`。
- **统一日志与崩溃记录（AUD2-5）**：新增 `slime/logging_setup.py`（Layer0 纯 stdlib）：
  `setup_logging()` 给根 logger 装 `RotatingFileHandler(logs/slimel.log, 5MB×3, UTF-8)`（幂等、不依赖 stderr）；
  `install_excepthooks()` 安装 `sys.excepthook` / `threading.excepthook` / `sys.unraisablehook` 并链式调用原钩子，
  traceback 落同一文件；`enable_faulthandler()` 写 `logs/faulthandler.log`。`slime_ball.main()` 启动时按序接入。
  新增 `test_logging_setup.py`（6 用例）。
- **抓屏纯逻辑跨平台抽取（AUD1-4）**：`vision/capture.py` 抽出并在主路径真实调用
  `normalize_frame_size` / `clamp_crop_rect` / `resolve_effective_mode` / `decide_affinity_fallback`；
  新增 `test_capture_logic.py`（35 用例，非 win32 不再 skip 逻辑分支）与 `docs/qa_windows_checklist.md`
  （affinity / affinity+hack / 回退 off / opacity / off 六组场景 × Win10/Win11 × 100%/125%/150% 手工回归清单）。
- **控制通道与消息总线加固测试**：新增 `test_message_hub_limits.py`（7）、`test_runtime_hardening.py`（6）、
  `test_script_lifecycle.py`、`test_update_service_busy.py`（4）、`test_autostart_shutdown.py`（5）、
  `test_version_consistency.py`（5）、`test_update_backup_service.py`（8）。

### Fixed
- **抓屏重入与销毁保护（AUD2-6）**：`ScreenCapture._grab` 加 `_grabbing` 重入保护与 `_running` 运行标志；
  opacity 模式在 `processEvents` 后复查是否已 stop / 窗口已销毁（`shiboken6.isValid`，缺失时回退
  `try/except RuntimeError`），已停止则放弃本帧不再恢复透明度；`setWindowOpacity` 全部包 `RuntimeError`、
  `grabWindow` 同步兜底——解决嵌套事件循环期间关窗触发 paint/quit 导致的 `RuntimeError`。
- **合成器缓冲复用（AUD2-7）**：`SlimeRenderer` 持有可复用 `_buf`（IW×IH）与 `_scaled`（窗口尺寸）QPixmap，
  仅尺寸变化才重建，每帧只 `fill(transparent)` 重绘 + 关闭 `SmoothPixmapTransform` 的 `drawPixmap` 最近邻放大；
  稳态每帧 QPixmap 构造 2→0。新增 `test_compositor_buffer.py` 5 用例，IDLE 身体层与 MENU overlay 分别与旧算法
  逐像素 SHA-256 完全一致。
- **卸载/重载等待在飞动作（AUD2-11）**：`ScriptManager.unload_script(..., drain_timeout=ACTION_DRAIN_TIMEOUT)`
  在执行 `on_disable` / 自启 stop 钩子前轮询排空该脚本 `running_actions`（默认 5s，超时 warning 继续；
  当前线程即该脚本 worker 时跳过避免自等死锁），`reload_one` 同样生效——普通 `on_action` 不再与卸载/重载并发。
- **安装结果定时器（AUD2-8）**：`ScriptMenuHost` 的成功停留改绑 receiver 的 `QTimer(parent=ctx)` 单次定时器
  （保存引用防 GC、重复进入先停旧）；`back_to_script_page` 先判 `ctx.menu.model.stack[-1][0] == "安装结果"`
  才 pop，hold 期间用户翻页不再被误 pop。
- **更新检查 `_busy` 竞态（AUD2-12）**：`UpdateService.check_now` 只在主线程置 `_busy=True`，worker 只发信号
  （emit 失败用 `QTimer.singleShot(0, self, ...)` 兜底回主线程），`_on_check`/`_on_check_failed` 第一行清
  `_busy`；连续两次检查不再并发、失败后可恢复。
- **退出 stop 钩子超时预算（AUD2-13）**：`AutostartHost.shutdown(ctx, budget=STOP_BUDGET_SECONDS=5.0)`
  把每个 stop 钩子放 daemon 线程并发执行，统一 deadline join，超时记 warning 继续退出——慢钩子不再卡死窗口关闭。
- **静默异常记录（AUD1-6）**：`manager.shutdown` 两处、`installer.cancel` 一处的 `except Exception: pass`
  改为 `logger.debug(..., exc_info=True)`。
- **版本号单一来源（AUD1-3）**：`slime.__version__` 改由 `_read_version()` 读项目根 `slime-version.json`
  （缺失/损坏回退 `0.0.0` 并 warning）；`pyproject.toml` / `slime-version.json` / `__version__` 三处一致由
  `test_version_consistency.py` 守卫。

### Security
- **消息总线读取上限（AUD1-2）**：`Content-Length` 非法/负值按 0，超 `MAX_BODY_BYTES = 1 MiB` 直接回 `413`
  且不读 body；正常读取钳位 `min(length, MAX_BODY_BYTES)`——本地内存不再被声明长度打爆。
- **消息总线 token 恒定时间比较（AUD1-5）**：`!=` 改 `hmac.compare_digest`（两侧统一 UTF-8 编码）。
- **控制通道加固（AUD2-9）**：并发连接上限 `MAX_CONNECTIONS=16`（超限回 `BUSY` 关闭）；收发上限
  `MAX_MESSAGE_BYTES=64 KiB`（`recv_bytes + pickle.loads`，超限/坏数据不崩服务）；POSIX socket 迁入
  `$TMPDIR/slimel-<uid>/` 0700 私有目录并 `chmod 0600`（unlink 前校验 `S_ISSOCK` 与父目录）；
  `stop()` 自连接唤醒 accept、join 监听线程 1s、在飞连接 1s 预算并清理 socket。
- **单实例互斥量（AUD2-10）**：Windows `CreateMutexW(None, True, name)` 初始拥有，`ERROR_ALREADY_EXISTS`
  的句柄只 `CloseHandle` 不 `ReleaseMutex`；退出仅释放自有句柄。残留等待由一次 `sleep(0.3)` 改为 5×0.06s 重试。

---

## [0.2.3] - 2026-12-31（设置 → 脚本管理）

> 基线 0.2.2（287 passed / 10 skipped，覆盖率 78.09%）。补齐 14012「允许第三方脚本」
> 缺失的设置交互入口：右键菜单「设置」子级新增「脚本管理」子页，支持全局开关、
> 逐脚本启用/禁用与删除。

### Added
- **设置 → 脚本管理入口**：`build_settings_submenu` 在「开机自启动」之后新增
  「脚本管理」子菜单（`getattr(host, "script_host", None)` 兜底，无 script_host 的
  测试宿主不崩）。
- **全局开关交互（14012）**：管理页首行显示「允许第三方脚本：开/关」；开启走
  「开启第三方脚本」风险确认页（确认后 `save_pref` 落盘 → 改 `cfg` → `set_allow_third_party`
  → `reset_after_reload` → 刷新菜单保持当前页）；关闭直接生效、不弹确认。
- **逐脚本启用 / 禁用**：管理页列出全部脚本（内置 + 第三方），每脚本进子页可
  「○ 禁用脚本」/「✓ 启用脚本」。禁用 = 不加载（不 import、不进「脚本」菜单），
  保留配置与编号（`unload_script(reclaim_id=False)` + `disabled_ids`，`allocator.rebuild`
  一并传保留 id 防编号漂移），并持久化到 `_disabled.json`（`{"version":1,"disabled":[...]}`，
  tmp + `os.replace` 原子写，损坏自动备份 `.bak` 自愈）。内置脚本仅可禁用、不可删除。
- **删除脚本**：仅第三方可删，二次确认（「删除脚本·<name>」→「✓ 确认删除」），
  删除后一并清配置（`config_store.drop`）、编号（allocator 回收）、自启勾选
  （`autostart.forget`）与禁用记录。

### Security
- **删除路径守卫**：`ScriptManager.delete_script` 拒绝内置脚本、符号链接、以及
  resolve 后不在脚本根目录下的路径（拦 Windows junction 越界）；`shutil.rmtree` 抛
  `OSError` 时返回失败且不删一半、不清任何记录。

---

## [0.2.1] - Unreleased（工程硬化）

### Perf
- **跨帧边缘表缓存（PERF-1）**：`slime/vision/lens.py` 原每帧在
  `_build_edge_table` 内循环 720 次 `QPainterPath.pointAtPercent`（离屏基准
  ~4.5ms/帧），改为按形状签名跨帧复用边缘表——签名（状态 / R / 中心偏移 / 触手 /
  膜 / 尾迹 / 漫游 / 忙碌波 / 额外形状等运行时形状输入）不变时跳过重建，仅 MENU
  状态因面板连续形变不缓存。缓存落在新增的 `FrameCache.xframe_edge`（经
  `LegacyFields._xframe_edge` property 兼容）。300 帧离屏实测 `pointAtPercent`
  由每帧 720 次降至平均 168 次（重建 70/300，命中率 77%），tottime ~4.5ms→~1.06ms/
  帧。新增 `test_lens_cache.py` 5 用例。
- **numpy↔QImage 缓冲复用（PERF-2）**：`lens.distort` 与 `shape_gradient` 原每帧
  有多次整图分配/拷贝（`frombuffer().copy()`、`np.zeros_like`、结尾 `.copy()` 等），
  改为只读复用 QImage 缓冲做采样源、并直接写进新 QImage 的自持缓冲（`QImage(w,h,…)`
  + `fill(0)` + `np.frombuffer(bits())`），去掉每帧 numpy 整图拷贝与结尾脱离拷贝，
  由 QImage 自持数据、生命周期不依赖 numpy 保活。新增 `test_lens_distort.py` 校验
  球内填充/球外透明的像素正确性。
- **光标倒影缩放缓存（PERF-3）**：`cursor_mirror.py` 原每帧对光标图案做两次
  `scaled()`（模糊先缩后放），鼠标不动时重复计算。改为按（源 QPixmap 身份、目标
  尺寸、blur）跨帧缓存缩放结果（`FrameCache.cursor_mirror` + `LegacyFields.
  _cursor_mirror_cache`），命中时复用同一 QPixmap，`scaled` 仅在光标图样刷新或
  尺寸/blur 变化时触发。抽取纯函数 `_scaled_cursor` 并新增 `test_cursor_mirror.py`
  4 用例（命中/失效）。

### Security
- **消息总线鉴权加固（SEC-1）**：移除 `message_hub.py` 中硬编码的
  `DEFAULT_TOKEN`（固定字面量），改为每安装随机生成（`secrets.token_urlsafe`）
  并持久化到 `slime/script/script_configs/_hub_token.json`（该目录已 gitignore，token
  不进仓库）；写入采用临时文件 + `os.replace` 原子替换，IO 异常降级为内存 token 不阻断
  主程序。CORS 由通配 `Access-Control-Allow-Origin: *` + 恒真 `Access-Control-Allow-
  Private-Network: true` 收紧为 Origin 白名单（模块常量 `ALLOWED_ORIGINS`，默认空），
  只对白名单来源回显放行头，阻断任意网页向 `127.0.0.1:18923` 跨域投递伪造 Cookie。
  外部脚本 / 浏览器扩展需读取 `_hub_token.json` 取得 token 并按其来源补齐白名单。
- 新增 `test_message_hub.py`：token 生成/持久化/复用、显式 token 优先、缺失与错误
  token 返回 403、CORS 白名单放行与拦截，共 12 个回归用例。

### Added
- **测试体系统一（TEST-1/TEST-2）**：8 个脚本式测试转 pytest 可收集，统一
  `QApplication.instance() or QApplication([])` 单例惯用法，`conftest.py` 仅设置
  `QT_QPA_PLATFORM=offscreen`；`test_capture.py` 加 `skipif(sys.platform != "win32")`
  （affinity 为 Windows 特性，Linux 跳过而非失败）。`pytest -q` 一次性 169 passed,
  10 skipped；coverage 76%。
- **静态检查与 lint（QA-1/QA-2）**：接入 mypy 与 ruff，`pyproject.toml` 增加
  `[tool.mypy]` / `[tool.ruff]` 配置。`mypy slime/ slime_ball.py` 归零（修正约 78 处：
  Qt 未限定枚举全部限定、2 处错误 `TYPE_CHECKING` 导入、`_union_paths` 返回类型、
  `_deform_*` 标量/数组注解、wander 返回类型、message_hub 鉴权 None 收敛等）；
  `ruff check .` 归零、`ruff format --check` 通过（全仓 171 文件已格式化）。
- **CI 流水线（CI-1）**：新增 `.github/workflows/ci.yml`，push/PR 门禁 =
  ruff lint → ruff format --check → mypy → 架构护栏 → pytest（offscreen）+ coverage
  （阈值 75%）。矩阵覆盖 Python 3.10/3.11/3.12。

### Changed
- **依赖单一事实源 + 锁（DEP-1）**：删除漂移的 `requirements.txt`（此前缺
  `cryptography`/`tomli`），统一由 `pyproject.toml` 声明依赖；README 快速开始改
  `pip install -e .`。新增 `uv.lock`（uv 生成，覆盖 PySide6/numpy/cryptography/tomli
  及 dev 依赖），实现可复现安装。
- **UA 版本号动态化（DEP-1）**：`downloader.py` 与 `engine.py` 中硬编码的
  `Slimel-Updater/0.1.33` 改为运行时读安装根目录 `slime-version.json` 的版本号
  （新增 `state.core_version` 与 `UpdateEngine._user_agent`），UA 随版本自动更新。
  新增 `test_update_ua.py` 4 用例。

---

## [0.1.34] - 2026-12-14（设置持久化 / 折射开关重启生效）

### Fixed
- **透镜折射开关重启失效**：根因是 `SlimeConfig` 只有运行时值、没有任何核心配置落盘，菜单回调
  确实改了 `refract_enabled`（会话内立即生效），但重启后重新构造 `SlimeConfig()` 回到默认
  `True`。新增 `slime/config/persist.py`，把菜单改过的标量项写入安装根目录 `user_prefs.json`，
  启动时回填；白名单限定 `SETTINGS` 中 `editable=True` 的 bool/int/float 项与显式枚举的
  `capture_mode`/`capture_fallback_on_unsupported`，数值按 `vmin/vmax` 钳位，损坏/超长/类型
  不符一律丢弃，写盘用临时文件 + `os.replace` 原子替换。文件放安装根目录是因为更新器只替换
  `slime/` 与 `slime_ball.py`，升级 core 不会清掉偏好。
- **关折射后仍每 100ms 抓屏**：`_apply_capture_state()` 按 `refract_enabled and capture_mode
  != "off"` 启停 `ScreenCapture`，关闭时清空 `_bg_pix/_bg_ox/_bg_oy`；`frame_sources.
  prepare_background()` 在折射关闭时提前返回，不再裁剪/扭曲。

### Added
- `test_config_persist.py`（27 项）：默认值、落盘/回填、白名单、类型与范围、枚举取值、
  脏数据清洗、损坏/超长/缺失文件、原子写无 `.tmp` 残留。

### Changed
- 版本号 0.1.33 → 0.1.34；`.gitignore` 忽略运行时生成的 `user_prefs.json`。

---

## [0.1.33] - 2026-12-10（core 更新机制 / 单实例控制通道 / 透镜折射开关）

> 本版只做 core 自己的更新闭环，不把 lpf 的防火墙、端口、打印路径搬进 core。
> 更新包仍是源码包，AES-GCM 只提高直接拿包的门槛，不提高逆向门槛；编译分发留到 P1。

### Added
- **单实例**：Windows 命名互斥量 / POSIX `flock`，配合 `instance.json` 的 PID 与控制通道探测；
  第二实例只唤醒已有窗口，不再各自加载脚本、各自绑端口。
- **本地控制通道**：`multiprocessing.connection` + JSON + token；Qt 主线程处理
  `ping/status/show/unload_script/load_script/stop`，供更新器两阶段替换使用。
- **更新器**：`update/manifest.json` schema 1、版本比较、HTTPS 下载、`.part`、
  sha256/大小校验、AES-256-GCM + PBKDF2-HMAC-SHA256 600k 解密、zip 路径穿越/后缀/体积检查、
  core 与脚本目录备份、保留策略、失败回滚。
- **更新菜单**：设置 → 更新，显示当前版本、打印服务版本、检查/安装、自动检查、
  下次检查、最近结果；更新器以独立 helper 进程运行，避免 core 自己停自己。
- **设置 → 透镜折射**：新增 `refract_enabled`（8020），控制真背景折射；关闭后仍保留
  伪折射亮带（由 `refract_rim_width/alpha` 控制）。
- 新增 `test_update_manifest.py`、`test_update_engine.py`、`test_refract_switch.py`。

### Changed
- 版本号 0.1.32 → 0.1.33；依赖新增 `cryptography>=41`（解包需要）。
- 更新只替换 core 自身与 `slime/script/scripts`，不碰 `script_configs`；脚本更新走两阶段
  卸载/加载，节点身份变化会回滚。

### Security
- 更新包仍用项目现有 `SLIMEENC1` 容器；下载令牌与解压密码只从环境变量/输入框进入，
  不写进命令行、不落配置文件。

---

## [0.1.32] - 2026-12-09（合并版：本体 Windows 开机启动 + 自启动审查修复）

> 本版把两条并行的 0.1.31 工作线合并为一个发布：本仓库的脚本自启动生命周期审查修复，
> 以及用户上传分支的「Slime 本体随 Windows 登录启动」。两套能力独立：本体开机启动
> 负责拉起主程序，脚本自启动负责主程序起来后拉起脚本。

### Added
- **本体开机启动注册**（`slime/autostart/boot.py`，零 Qt、可注入假注册表测试）：
  - 写 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，值名固定 `Slimel`；
  - 命令按运行形态生成：冻结包指向 exe；源码/pip 安装优先 `pythonw.exe` +
    `slime_ball.py` 绝对路径（无控制台黑框，不依赖启动时工作目录）；
  - `status()` 五态：`unsupported / disabled / enabled / stale / error`；
    项目移动、换 venv 导致旧路径失效时显示 `stale`，点击即重写修复；
  - 不用管理员权限、不建计划任务、不产生 .lnk/.bat；重复 enable/disable 幂等。
- **设置页顶部新增本体开关**：`设置 → 开机自启动` 第一段
  `○/✓ 开机启动 Slime（登录后自动运行）`；失效显示
  `⚠ 开机启动路径已失效，点此修复`，非 Windows 显示「当前系统不支持开机启动」。
  开关直接读注册表，不在本地另存一份状态，避免与系统真实状态分叉。
- 新增 `test_bootstart.py`（43 条断言）：命令生成/引号、状态机、幂等、
  旧路径修复、脏类型、读写异常、非 Windows、菜单文案与点击；已注册进
  pyproject `testpaths`、`run_tests.sh`、`run_tests.bat`（回归 19→20 套）。

### Fixed
- **P0 延迟窗口内取消仍启动**：`_on_timer` 到点后重新检查 `state.is_enabled()`；
  用户在主程序启动后的延迟窗口内取消勾选，不会再拉起服务。
- **P0 退出/重载后挂起定时器仍触发**：用每个脚本一个可取消的 `QTimer` 替换不可撤销的
  `QTimer.singleShot`；`shutdown()` / `reset_after_reload()` 递增 `_state_epoch`、置
  `_closing`、取消并回收所有未到点定时器，旧完成回调也不再改新状态。
- **P0 超大 `delay` 导致启动崩溃**：解析层与宿主双重钳位到 0~60 秒，非法值回退全局；
  写错 `delay` 不再能让 `SlimeBall` 构造抛 `OverflowError`。
- **P1 start/stop 并发与记账过早清除**：`invoke_autostart` 增加 `on_done(ok)`，宿主在
  动作线程完成后才清 `_started`（成功清、失败保留可重试）；宿主对启动中的停止请求
  先排队、启动完成后再提交；引擎为每个脚本增加生命周期 `RLock`，任务页/自启动的
  start/stop 即使 action id 不同也串行执行；停止运行期间菜单显示「正在停止」。
- **P1 刷新/卸载阻塞与残留**：文档明确卸载/刷新在主线程调用停止入口，停止入口必须
  快速、幂等；`reset_after_reload()` 全量刷新用 `skip_no_stop=True`，有启动无停止的
  脚本不自动重启，避免旧监听未停、新实例又占端口。
- **P2 菜单/状态语义**：「刷新自启动列表」现在真正重扫 `scripts/`；任务页手动执行
  `stop_action` 会同步清掉自启记账；菜单按 `running_phase` 区分启动/停止。
- **P2 脚本生命周期加固**：脚本服务启动失败时回滚已创建组件；
  清理组件用统一 deadline 逐个 join（最坏约 2 秒而非 5×2 秒）；
  停止动作与自启菜单的只读查询不再创建服务实例。
- **P2 文档/测试**：修正空表、delay 上限、停止线程、无停止入口刷新等说明；
  `test_autostart.py` 由 77 条增至 100 条，新增延迟内取消、shutdown 后不触发、
  超大 delay、start/stop 完成回调、「正在停止」、刷新重扫、无停止入口重载等时序用例。
- 修复 `docs/` 下历史重构文档的乱码文件名（原始 0.1.29 包遗留）。

### Compatibility
- 脚本侧 `[tool.slimel.script.autostart]` 契约不变；依赖自启停止/回滚语义的脚本需同步升级配合新实现。
- 本体开机启动仅 Windows；Linux/macOS 菜单显示不支持。它是「用户登录后启动」，
  不是 Session 0 内核服务。

## [0.1.31] - 2026-12-09（自启动生命周期审查修复）

> 该分支已并入 0.1.32；修复明细见上方 0.1.32 的 Fixed。保留此条用于版本追溯。

## [0.1.30] - 2026-12-08（脚本随主程序自启动：声明式注册 + 设置子页 + 本次启动）

> 命名说明：这里的「开机自启动」是**随 Slimel 主程序启动**，不是写入操作系统
> 开机项；主程序退出后服务随之结束（有停止钩子的脚本会先被调用）。

### Added
- **脚本自启动注册表**（独立 Layer2 子包 `slime/autostart/`，不塞进主窗口）：
  - `state.py`：`script_configs/_autostart.json` 勾选状态（原子写、损坏自动备份重建）；
  - `menu.py`：「设置 → 开机自启动」子页组装（勾选 / 本次启动 / 停止 / 脚本自定义项）；
  - `host.py`：`QTimer.singleShot` 延迟调度（0.1.32 起改为可取消 `QTimer`）、手动启停、退出收尾（唯一碰 Qt 处）。
- **声明式注册**：脚本在 `pyproject.toml` 写 `[tool.slimel.script.autostart]`
  （`enabled/action/stop_action/delay`，全部可选）。不写=完全不参与，脚本零改动。
  解析在 `slime/script/autostart_decl.py`（引擎侧、零 Qt）。
- **启动入口自动回退**：`on_autostart` → `action`+`on_action` → `run`；
  停止入口：`on_autostart_stop` → `stop_action`+`on_action`。
  加载期解析失败只告警并在自启页标 `[自启异常]`，不把脚本判坏。
- **可选脚本自定义自启菜单**：`get_autostart_menu(ctx)` /`on_autostart_action(ctx,id)`，
  渲染为 `▤ 名称 · 自启菜单` 子页；只有菜单没有动作时全部置灰只读。
- **「本次启动」一次性入口**：`▶ 本次启动：名称` 只拉起当前进程、不写持久化，
  对应 `AutostartHost.start_once()`；满足「平时不自启、这次想用」的场景。
- 新配置 `14010 autostart_delay_seconds`（全局延迟，默认 2 秒，0~60）、
  `14011 autostart_stop_on_exit`（退出时是否调用停止钩子，默认开）。
- 新增 `test_autostart.py`（77 条断言）：声明解析/状态持久化/三种入口/防重入/
  自定义菜单/勾选切换/本次启动/退出收尾/延迟调度/设置页接入；已注册进 pyproject
  `testpaths`、`run_tests.sh`、`run_tests.bat`（回归由 18 套增至 19 套）。

### Changed
- `ScriptManager`：新增 `get_autostart_items()` / `get_autostart_menu()` /
  `invoke_autostart()` / `invoke_autostart_action()` / `run_autostart_blocking()`；
  把原 `invoke_action` 的线程池提交/防重入/刷新逻辑抽成 `_submit_background()` 复用，
  任务动作行为保持不变。
- `SlimeBall` 只加三行接线：`_init_modules` 构造宿主、`__init__` 末尾排调度、
  `closeEvent` 先停自启服务；设置子菜单由 `ui/menu/builder.py` 挂入独立子页。
- `ScriptInstance` 新增自启动规格与 `on_autostart*` 能力探测字段。

### Docs
- `SCRIPT_GUIDE.md` 新增 **§12 随主程序自启动（注册细则）**：三种作者姿势、
  入口优先级、菜单语义、持久化优先级、线程模型/硬约束、自定义菜单、完整示例、
  排查清单与旧宿主兼容；并补 §3.6 字段表与 §4 钩子签名。
- `README.md` 更新菜单说明、项目结构、扩展说明与测试套数；`DEV.md` 补模块分层。

### Compatibility
- 未声明 `autostart` 的脚本行为零变化；旧宿主（<0.1.30）读取 pyproject 时忽略
  该表，脚本仍可手动加载/启动。

## [0.1.29] - 2026-11-13（修复 Win10 透明分层窗口抓屏闪烁：affinity 失败安全降级 + 实验性顺序 hack）

### 背景与根因
- 主窗口为逐像素透明窗口（`FramelessWindowHint | WindowStaysOnTopHint | Tool` +
  `WA_TranslucentBackground`，带 `WS_EX_LAYERED`）。为实现球后背景折射，
  `slime/vision/capture.py` 每 100ms 抓屏，先尝试
  `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` 让窗口对抓屏隐身；
  失败则回退 opacity 模式（抓帧瞬间 `setWindowOpacity(0)` 再恢复）。
- **Win10（如 19045）不支持对逐像素透明分层窗口设置 display affinity**，
  固定返回错误码 8（错误码有误导性，并非内存不足）。纯 Win32 与 Qt 双重复现确认：
  只要窗口带 `WS_EX_LAYERED` 即失败，与 Qt/Python/驱动版本无关；Win11 已修复
  （同机对等矩阵全部成功）。旧逻辑在 affinity 失败后无条件回退 opacity，
  导致窗口每 100ms 透明度 0→1 切换（每秒约 10 次消失/出现），即用户看到的闪烁。

### Fixed
- **affinity 失败默认安全降级，从源头消除闪烁**：`ScreenCapture.start()` 不再无条件
  回退 opacity。当系统不支持 affinity 时，按新配置
  `capture_fallback_on_unsupported` 处理；默认 `off`：不启动抓帧定时器、窗口全程
  保持可见，仅记录 warning 与不支持原因，杜绝透明度来回切换。
- 修正设置表 8009 `capture_mode` 的描述（原文误写“affinity=Win10零闪烁”，与
  Win10 实际行为相反），改为中性的“affinity=抓屏隐身 / opacity=兼容回退 / off=关闭”。

### Added
- 新配置 8018 `capture_fallback_on_unsupported`（str，默认 `off`，取值
  `off`/`opacity`）：系统不支持 affinity 时的回退策略；`opacity` 可显式保留旧行为。
  非法取值在 `__post_init__` 中 warn 并归一化为 `off`。
- 新配置 8019 `capture_affinity_hack`（bool，默认 `False`）：实验性顺序 hack 开关。
- 实验性顺序 hack `_apply_affinity_order_hack`：临时移除 `WS_EX_LAYERED` → 设置
  `WDA_EXCLUDEFROMCAPTURE` → 恢复分层样式，并读回校验，让 Win10 分层窗口也能成功
  排除、保留折射效果。默认关闭，需显式开启。
- 抓帧自愈 `_ensure_affinity` + `_read_affinity`：每次抓帧前读回确认窗口仍处于排除
  状态，Qt 重建原生窗口导致 affinity 丢失时自动重新应用；无法恢复则停定时器并安全
  降级为 `off`，避免反馈循环。
- 新增只读状态属性 `affinity_ok` / `effective_mode` / `unsupported_reason`，便于宿主
  与诊断读取实际生效模式。
- 新增 `test_capture.py`（10 个用例）：覆盖安全降级、opacity 回退、显式 off/opacity、
  hack 成功/失败、自愈与无法恢复、配置归一化；已注册进 pyproject `testpaths`、
  run_tests.bat、run_tests.sh（回归由 17 套增至 18 套）。

### Changed
- 版本号三处升至 **0.1.29**：`slime-version.json`、`pyproject.toml`、
  `slime/__init__.py`。
- `capture.py` 模块 docstring 更新，补充 Win10 分层窗口限制、安全降级与顺序 hack 说明。

### 验证
- 架构护栏 `test_architecture.py`：**18 项全绿**（含 config 双写一致性、分层依赖、
  叶子模块零 QtWidgets 等），护栏未被冲破。
- 新增 `test_capture.py`：**10 个用例全绿**。
- Win10 故障机实机验收（真实平台，非 offscreen）：
  - 默认配置：affinity 失败后安全降级，`effective_mode=off`、抓帧定时器不启动、
    窗口全程可见、opacity 恒为 1.0，**不再闪烁**；
  - 开启 hack：`affinity_ok=True`、真实窗口读回 `0x11`、抓帧定时器运行（保留折射）、
    opacity 恒为 1.0，**保留折射且不闪**。
- hack 稳定性：真实运行 4 秒持续采样，affinity 恒为 `0x11`、opacity 恒为 1.0、
  模式恒为 affinity、帧正常抓取，未发生中途降级。
- 全量回归说明：除以下两个**在 0.1.28 原始代码上同样存在、与本版本无关的环境/部署
  失败**外，其余 16 套全部通过——
  - `test_gfx.py` 文字居中 2 项：offscreen 平台默认字体度量偏差；
  - `test_script_system.py`：当前部署的 `scripts/` 缺 `emotion_cycle` 示例脚本，
    与测试期望的两个示例不符。
  已用备份的 0.1.28 代码对等复现，确认非本版本引入，未在本次范围内改动。

## [0.1.28] - 2026-09-17（黑盒化阶段六：数学叶子门面收尾 + 测试/打包清单总核对）

执行《slime 继续黑盒化整合计划 v2》阶段六（小收尾）。**纯导入收敛与清单核对，
不改任何数值、几何、外观与时序**。计划号段原写到 0.1.27，阶段六含真实代码改动，
按铁律 9（patch 递增、号段不回收）顺延为 **0.1.28**。

### Changed
- **删除 physics.smooth_path 迷你门面**（与 D7 门面收敛同思路）：F2 把
  `smooth_path`（QPainterPath 几何，非数值物理）下沉到 `gfx.smooth` 后，physics
  一直 re-export。本版本让仅有的两个消费者直接从权威实现导入，随后删除 re-export：
  - `slime/shapes/boolean.py`：`from ..physics import smooth_path` →
    `from ..gfx.smooth import smooth_path`（与既有 gfx.primitives 导入归组）；
  - `slime/behavior/body/path.py`：`from ...physics import smooth_path` →
    `from ...gfx.smooth import smooth_path`；
  - `slime/physics.py` 删除 `from .gfx.smooth import smooth_path`，自此 physics 成为
    不依赖 gfx 的纯数值数学叶子（仅 spring/angle_diff/lerp_angle/clamp）；
  - physics.py 与 gfx/smooth.py 的过渡性 docstring 同步更新；test_gfx 本就直接测
    gfx.smooth，不受影响。
- **测试清单总核对（计划阶段六 4a）**：脚本严格集合比对确认 pyproject `testpaths`、
  run_tests.sh、run_tests.bat 三处与磁盘上 17 个 test_*.py **完全一致**（集合相等，
  无缺漏/多余；含 test_expression、test_script_host、test_input_router）。sh 用
  `${#RESULTS[@]}` 动态计数、bat 硬编码“17 套”，均准确，无需改动。
- **打包配置复查（计划阶段六 4b）**：阶段三已把 pyproject 改为
  `[tool.setuptools.packages.find] include=["slime*"]`；复查 setuptools 发现
  **15 个包**（阶段三 14 个 + 阶段五新增 slime.config），py-modules 含 slime_ball，
  子包当刻可安装，无遗漏。
- **经评估不动项（遵循计划“可不动/不建议拆”）**：
  - physics.py + boundary.py 并入 `foundation/`：计划自评“价值不大、移动触及较多
    导入”，且二者本就是清晰的 Layer0 叶子，**不并入**，避免为拆而拆；
  - states.py（316 行）：内聚的单一状态机，计划明确“不建议为拆而拆”，**保持现状**。
- `DEV.md` §3 目录树/分层块中 physics 的 smooth_path re-export 表述同步更新。
  版本号升至 **0.1.28**。

### 验证（零行为变更）
- 架构护栏 `test_architecture.py`：**18 项全绿**；全量回归 `run_tests.sh`：**17 套全绿**。
- 固定 seed（20260916）三场景 **wander / demo / idle 各 300 帧逐帧对拍**（基线
  0.1.27 / commit a80c592）：**differing = 0**（smooth_path 仅改导入来源，几何输出逐字节不变）。
- 实测 `import slime.physics` 已无 smooth_path 属性，两消费者与 slime_ball 导入正常。

## [0.1.27] - 2026-09-17（黑盒化阶段五：config.py 去巨型化，拆为 slime/config/ 子包，纯结构拆分）

执行《slime 继续黑盒化整合计划 v2》阶段五：把 690 行混装的单文件 `config.py` 拆为
内聚的 `slime/config/` 子包。**纯结构拆分，dataclass 字段、默认值、SETTINGS 规格表、
编号、查询逻辑逐字节保留，不改任何数值与行为**（git mv 保留 config.py → config/config.py
历史；SETTINGS 等代码体由脚本按行精确切片，无手抄改动）。

### Changed
- 新增子包 `slime/config/`，按职责拆为 5 个模块 + 统一 `__init__`：
  - `config.py`：SlimeConfig dataclass（运行时实际值 + `__post_init__` 合法性钳位），
    仅依赖 dataclass/PySide6.QtGui.QColor 与联邦切片 `..ui.config.UIConfig`；
  - `spec.py`：SettingSpec（frozen dataclass），SlimeConfig 仅作前向字符串注解，
    运行时不导入 config.config，子包内无环；
  - `color.py`：qcolor_to_tuple / qcolor_from_tuple（QColor ↔ 元组）；
  - `settings_table.py`：15 个 CAT_* 分类常量、_cap_on 与整张 SETTINGS 规格表（201 项）；
  - `query.py`：get_editable_settings / get_setting_by_id / get_settings_by_category；
  - `__init__.py`：维持对外公开面，re-export SlimeConfig / SettingSpec / SETTINGS /
    三个查询 / qcolor 两个函数 / 15 个 CAT_*。
- **对外公开面不变**：所有 `from slime.config import X`（含 slime/__init__、
  script.registry、test_smoke 的 `import slime.config as C`、test_wander 的 qcolor
  往返用例）经包 `__init__` 解析，全仓消费者零改动；包内各模块仅 TYPE_CHECKING 引用
  SlimeConfig 的相对导入同样无需改。
- 依赖方向无环：color/spec 为叶子，config.config 单向依赖 ui.config（与原单文件一致），
  settings_table → spec，query → settings_table；架构护栏的分层（config 整体 Layer0，
  子模块 parts[1]=config）、无环、相对导入、禁 QtWidgets 全部沿用通过。
- 打包（铁律 10）：阶段三已把 pyproject 改为 `packages.find(include=["slime*"])`，
  config 子包自动纳入；本次构建 wheel 装到隔离 target 实测 config 五个子模块与
  slime.vision/ui.menu/panels/containers 均可导入、SETTINGS=201、slime_ball.py 与
  script 数据文件齐全。
- `DEV.md` §3 目录树/分层块与 §7 配置系统同步登记 config 子包；`docs/ctx_contract.md`
  重生成（config 非 ctx 访问者，被访问名字数 126、内容零变化）。版本号升至 **0.1.27**。

### 验证（零行为变更）
- 架构护栏 `test_architecture.py`：**18 项全绿**，含 test_config_double_write_consistency
  （dataclass 字段（除 ui 聚合切片）== SETTINGS.key 一一对应、id 唯一升序、无旧扁平
  兼容门面）原样通过。
- 全量回归 `run_tests.sh`：**17 套全绿**（含 test_ui_config、test_smoke 的
  `import slime.config as C`、test_wander 的 qcolor 往返用例）。
- 固定 seed（20260916）三场景 **wander / demo / idle 各 300 帧逐帧对拍**（基线
  0.1.26 / commit 9c4c9cb）：**differing = 0**。
- wheel 安装态导入验证通过。

## [0.1.26] - 2026-09-17（黑盒化阶段四：panels/ui/containers 三处归位，纯结构移动）

执行《slime 继续黑盒化整合计划 v2》阶段四：把三个仍散在 `slime/` 顶层、但归属已
明确的模块各归其位。**纯结构移动，不改任何算法、数值、外观、菜单文案与状态机时序**
（git mv 保留历史），按计划拆为 3 个独立 commit，每处归位单独跑绿后再继续。

### Changed（三处归位）
1. **form_view → panels**：`slime/form_view.py` → `slime/panels/form_view.py`，
   panels/ 自此聚齐 protocol/base/form_view/form_controller 完整面板子系统。
   - 包内相对导入随层级改：`panel_base` 改同包 `.panel_base`，gfx 三件套与
     TYPE_CHECKING 的 config 改两点（`..gfx.*` / `..config`）；
   - 消费者：slime_ball 改 `from slime.panels.form_view import FormView`（与 panels
     导入归组），form_controller 的 TYPE_CHECKING 由 `..form_view` 改 `.form_view`，
     test_wander 用例同步；panels/__init__ 仍不导入 form_view（它用 QtWidgets，
     Layer0 包 __init__ 不得拉入）。
2. **menu_builder → ui.menu**：`slime/menu_builder.py` → `slime/ui/menu/builder.py`，
   主体「设置」子菜单构建归入菜单黑盒。
   - TYPE_CHECKING 的 config 改三点（`...config`）；docstring 更新：脚本子菜单不再
     “留在 slime_ball”，改为指向 `slime/script_host.py`（ScriptMenuHost），二者对称；
   - 唯一运行时消费者 slime_ball 改 `from slime.ui.menu.builder import ...`；
     builder 运行时零 Qt、零内部导入，不新增 UI_MENU_ZERO_QT 清单项。
3. **menu_snapshot → containers**：`slime/menu_snapshot.py` →
   `slime/containers/menu_snapshot.py`（菜单/表单打开前运动状态快照本质是状态读写）。
   - 文件运行时零内部导入，内部无需改；四处消费者按层级改相对导入：
     states `.containers.menu_snapshot`、panels/form_controller `..containers`、
     ui/menu/view `...containers`（三点锚到 slime）、slime_ball `slime.containers.menu_snapshot`；
   - 数据字段 `_menu_snapshot` / `kin.menu_snapshot`（eye/compat/kinematic_state）是
     状态属性，与模块归位无关，原样不动。
- 架构护栏 LAYER0 集合删除 form_view / menu_builder / menu_snapshot 三个散名
  （新路径分别落在 panels / ui / containers，均已按 Layer0 覆盖）。护栏总数仍 18。
- `docs/ctx_contract.md` 重生成（访问者模块名变为 panels.form_view /
  containers.menu_snapshot 等，被访问名字数 126 不变，无幽灵字段）；`DEV.md` §3
  目录树与 Layer0 分层块同步（补列 panels/containers 包、三文件移入对应子包）。
  版本号升至 **0.1.26**。

### 验证（零行为变更）
- 架构护栏 `test_architecture.py`：**18 项全绿**；每处归位后单独跑护栏 + 相关套件全绿。
- 全量回归 `run_tests.sh`：**17 套全绿**。
- 固定 seed（20260916）三场景 **wander / demo / idle 各 300 帧逐帧对拍**（基线
  0.1.25 / commit 1e09cbd）：**differing = 0**。

## [0.1.25] - 2026-09-17（黑盒化阶段三：视觉采样/折射簇归并 slime/vision/ 子包，纯结构移动）

执行《slime 继续黑盒化整合计划 v2》阶段三：把围绕「抓屏 → 系统光标 → 球面折射 →
本帧缓存协调」的 4 个顶层散文件归并为内聚的 `slime/vision/` 子包。**纯结构移动，
不改任何算法、数值、外观与状态机时序**（git mv 保留历史）。

### Changed
- 新增子包 `slime/vision/`，4 个文件整体迁入：
  - `capture.py`（ScreenCapture 降频抓屏）、`cursor_capture.py`（Windows 系统光标
    GetIconInfo 抓取）、`lens.py`（numpy 球面折射 distort + 边缘表帧缓存）、
    `frame_sources.py`（协调入口 prepare_background / fetch_cursor_pixmap /
    end_frame_caches）；
  - 新增 `vision/__init__.py` 统一导出公开面：ScreenCapture、get_system_cursor、
    distort、begin/end_edge_table_cache、prepare_background、fetch_cursor_pixmap、
    end_frame_caches（`_edge_table` 为包内私有，render 直接从 `vision.lens` 导入）。
- 包内相对导入随目录加深调整：vision 内 lens/frame_sources 引用 behavior.body.path
  由一个点改为两个点（`..behavior.body.path`），同包互引保持一个点
  （`.lens` / `.cursor_capture`）；TYPE_CHECKING 的 config 引用同步改为 `..config`。
- 全仓消费者改指新包（不留过渡门面，按 D7 结论内部直接改指）：
  - `slime_ball.py`：capture / lens / frame_sources 三处导入改 `slime.vision.*`；
  - `render/gradient.py`、`render/layers/cursor_mirror.py` 的 `_edge_table` 导入改
    `..vision.lens` / `...vision.lens`；
  - `test_wander.py`：cursor_capture 降级用例与 lens.distort 用例改指 `slime.vision.*`。
- 架构护栏分层集合同步：LAYER2 去掉散名 lens / frame_sources、登记 `"vision"`；
  LAYER0 移除 capture / cursor_capture（二者随 vision 走 Layer2；capture 仍只用
  QtGui、cursor_capture 非 Windows 返回 None 的降级行为原样保留）。护栏总数仍 18。
- **打包白名单修复（铁律 10）**：`pyproject.toml` 的 `packages = ["slime",
  "slime.script"]` 改为 `[tool.setuptools.packages.find] include = ["slime*"]`
  自动发现——旧白名单只含两个包，pip 安装其实会缺 ui/render/behavior/containers/
  gfx/panels/shapes 等子包；改后 14 个 slime 子包全部随包安装，阶段五拆 config 子包
  也无需再动此处。已构建 wheel 并安装到临时 target 验证 `import slime.vision`、
  `slime_ball` 可导入、vision 各模块与 script 数据文件齐全。
- Windows 专属处理保持现状：cursor_capture 的 ctypes/wintypes 为模块级导入（在
  Linux/macOS 亦可 import），平台降级在 `get_system_cursor()` 内 `sys.platform !=
  "win32" → return None`；实测 Linux 下 `import slime.vision` 不炸、返回 None。
- `docs/ctx_contract.md` 重生成（访问者模块名随路径变为 vision.lens /
  vision.frame_sources，被访问名字数 126 不变）；`DEV.md` §3 目录树与分层块登记
  vision 子包。版本号升至 **0.1.25**。

### 验证（零行为变更）
- 架构护栏 `test_architecture.py`：**18 项全绿**（分层方向、无环、相对导入、
  ctx 无幽灵字段、render 层间隔离等）。
- 全量回归 `run_tests.sh`：**17 套全绿**（含 test_wander 的光标降级与 lens 折射用例）。
- 固定 seed（20260916）三场景 **wander / demo / idle 各 300 帧逐帧对拍**（基线
  0.1.24 / commit 95a4051）：**differing = 0**。
- wheel 安装态导入验证通过（slime.vision / slime_ball 可导入，get_system_cursor
  在 Linux 返回 None，script 随包数据文件不缺）。

## [0.1.24] - 2026-09-17（黑盒化阶段二：输入路由收编 input_router，行为/外观零变更）

继续执行《slime 继续黑盒化整合计划 v2》阶段二：把主窗口的鼠标输入判定与状态迁移
收编进新建 Layer2 模块 `slime/input_router.py`，Qt 事件处理收敛为薄壳。本阶段只搬
代码、改导入，**不改任何数值、手感、外观、状态机语义、菜单文案与页栈时序**。

### Added
- 新增 `slime/input_router.py`（Layer2，无状态、不持 ctx、全类型注解）：
  - `PressAction`（str 枚举：FORM_PRESS / FORM_CANCEL / MENU_CLICK / MENU_CLOSE /
    INSTALL_CANCEL / GRAB / OPEN_MENU / IGNORE / NONE）与 `PressResult` dataclass
    （action + 抓起涟漪所需的内部坐标 grab_local），作为路由结果协议；
  - `hit_body(ctx, gpos)`：身体/菜单形状命中判定 + `build_body_path` 异常时放行
    False 与每 5 秒一条的限流 warning（逻辑连同限流计数访问整体搬迁）；
  - `MouseVelocityTracker`：鼠标速度指数平滑采样器，持有上一帧全局位置，按
    REF_DT 归一化到 60fps 等效像素/帧（帧率无关），平滑速度仍写回 ctx.mouse_vx/vy；
  - `route_press / route_move / route_release`：按下/移动/松手的完整判定与状态迁移，
    迁移统一走 states 既有入口（begin_drag / open_menu / release_hang / release_drag），
    表单、菜单、安装取消、demo/wander 互斥、dragging/press_time 等副作用经 ctx 完成；
    仅把透明区 `e.ignore()`、抓起后的涟漪/粒子、QWidget.move 交还主窗口薄壳。
- 新增 `test_input_router.py`（第 17 套回归，**不建 QApplication** 的纯逻辑分支矩阵，
  44 条断言）：hit_body 真/假/异常限流；速度平滑的 60fps 与高刷屏帧率无关；按下的
  表单拦截、菜单左键命中/穿透、菜单右键关闭/安装中取消/穿透、身体左键抓起（真实
  begin_drag）、HANG 左键不重起 drag、右键开菜单/穿透、拖动中右键与中键 NONE；
  route_move 目标点；release 的 HANG 高速甩→FLY / 低速落→FALL / DRAG→IDLE / 非左键不消费。

### Changed
- `slime_ball.py`：`mousePressEvent / mouseMoveEvent / mouseReleaseEvent` 改为 3~8 行
  薄壳（委托 router，仅保留 Qt 事件 ignore、涟漪/粒子发射、窗口 move）；删除
  `_update_mouse_velocity` 方法；导入相应收窄（移除 math、未用的 states 常量与
  build_body_path）。主窗口 **559 → 474 行、45 → 44 方法**（只减不增）。
- `_hit_body` 在主窗口**保留一行薄壳**（`return hit_body(self, gpos)`）：
  `panels/form_controller`（Layer0）经 `ctx._hit_body(...)` 鸭子调用、冒烟用例直接
  断言该方法；Layer0 不能反向 import Layer2 的 router，故方法名与签名不变，仅改方法体。
- 鼠标上一帧位置采样 `prev_gpos` 从 `KinematicState` 字段迁入 `MouseVelocityTracker`
  （该字段原本只被速度采样使用）：同步从 `kinematic_state.py` 字段/initialize、
  `containers/compat.py` 兼容 property 三处移除；`kin.initialize(cx, qpoint, cursor_pos)`
  签名收敛为 `kin.initialize(cx, qpoint)`（仅主窗口一处调用）。dragging / press_time /
  drag_offset / mouse_vx/vy / bx/by 等运动状态字段**仍留在 kin**，router 经 ctx 读写；
  `_hit_body` 限流计数仍是主窗口实例属性（router 经 ctx 累加，不做模块级全局）。
- 分层护栏：`test_architecture.py` 的 LAYER2 集合登记 `input_router`（同层依赖
  behavior.body.path、向下依赖 states/physics，方向合法）；护栏总数仍 18 项，全部通过。
- `docs/ctx_contract.md` 用工具重生成（input_router 成为新的 ctx 访问者、prev_gpos
  移除），`--check` 无幽灵字段；`DEV.md` §3 分层目录树与 Layer2 说明登记 input_router。
- 版本号升至 **0.1.24**（pyproject.toml / slime/__init__.py）；run_tests.sh /
  run_tests.bat / pyproject testpaths 接入 test_input_router.py，回归 16 → 17 套。

### 验证（零行为变更）
- 架构护栏 `test_architecture.py`：**18 项全绿**（含 ctx 无幽灵字段、方法/行数上限、
  注解覆盖率、分层方向）。
- 全量回归 `run_tests.sh`：**17 套全绿**（含新增输入路由测试）。
- 固定 seed（20260916）三场景 **wander / demo / idle 各 300 帧逐帧对拍**（基线为
  0.1.23 / commit 2ce8dfd，手动 _tick 固定 dt=1/60，快照顶层/kin/eyes/membrane/
  intent/frames 数值叶子、粒子、窗口坐标与 build_body_path 逐元素）：**differing = 0**。

## [0.1.23] - 2026-09-16（黑盒化阶段一：脚本宿主 UI 收编 ScriptMenuHost，行为/外观零变更）

> slime_ball.py 中最后一块成体系逻辑——「脚本」子菜单构建与缺依赖 pip 安装状态机
> （18 个方法 / 约 197 行）——收编进新建的 Layer2 协调模块 `slime/script_host.py`。
> 协调层刻意放在 `slime/script/` 包之外，维持 script 子系统只依赖 config 的隔离边界。
> 只搬代码、改接线，不改任何菜单文案、页面栈时序与数值；固定 seed 三场景逐帧对拍
> differing=0，并新增一套离线用例专门锁住帧外的菜单/安装状态机。

### Added
- **`slime/script_host.py`（脚本宿主 UI 协调层，Layer2）**：
  - `ScriptMenuHost`：把 ScriptManager 菜单数据翻译成 `(label, callback)` 条目与动作子页
    （build_script_menu / build_action_items / run / toggle / action / reload / show_error）；
    完整承接缺依赖 pip 安装状态机（确认页 → 只读安装中页 → 成功/失败/取消结果页，含
    `QTimer.singleShot` 成功后自动返回脚本页）。
  - 模块级纯函数 `open_script_dir(script_dir)`：跨平台「打开脚本目录」（startfile/open/xdg-open）。
  - 不持有 QObject 信号、不长期持有 ctx：安装器 line/finished 信号以携带 ctx 的闭包连接，
    根菜单整刷经构造期注入的 `build_root_items` 回调，保证与主窗口 `_build_menu` 同一份 root。
- **`test_script_host.py`（第 16 套回归，离屏）**：假 ScriptManager + 假 PipInstaller，离线锁
  菜单六类分类与刷新幂等、动作子页 enabled/disabled、确认页文案、安装输出按 busy_max_lines
  滚动截断、成功/失败/取消与 reload_one=None/仍缺依赖/仍异常各结果页文案与页面栈、singleShot
  自动返回、安装单飞、open_script_dir 分派。

### Changed
- **Refactor**：`slime_ball.py` 行数 761→559、方法数 59→45（护栏上限 61/811，只减不增）。
  - 删除 14 个已迁方法（菜单构建/回调/安装状态机/打开目录）；安装状态 `_installer/_install_sid/
    _install_lines` 改由 host 持有；`PipInstaller` 导入移至 script_host。
  - 保留最薄接缝：`_reload_scripts` 改为「host.reload_scripts + 主窗口 _build_menu」一行薄壳
    （手动刷新仍回根页面，跨线程刷新仍走信号，语义不变）；`request_table/request_input/
    request_script_menu_refresh` 公共契约原样保留（后者即 scriptMenuDirty 信号发射接缝，天然留
    QObject 主窗口）；右键取消安装改委托 `script_host.cancel_install`。
  - 清理搬迁后成为死导入的 `os/subprocess/threading`（threading 本就未使用）。
- 架构护栏演进（阈值只减不增）：`LAYER2` 集合登记 `"script_host"`；新增
  `SCRIPT_BRIDGE_MODULES = {"slime.script_host"}` 白名单——`test_body_never_imports_script`
  仅豁免该协调层，另新增 `test_script_host_is_the_only_script_bridge` 限定它只许依赖
  `slime.script.installer`（引擎能力一律经 ctx.script_mgr 鸭子调用）。护栏总数 17→18。
- `run_tests.sh` / `run_tests.bat` 同步加入「脚本宿主测试」（15→16 套）；`pyproject.toml`
  testpaths 补入 test_script_host，并补回此前遗漏的 test_expression，使 testpaths 与 run_tests
  完全对齐（均 16 项）。script_host 为 slime 包一级模块，packages 白名单无需改动。
- 重生成 `docs/ctx_contract.md`（cfg/menu/script_mgr 读者新增 script_host；安装状态本就是
  主窗口私有、无主体经 ctx 访问，契约无幽灵字段）。

### 兼容性
- 菜单条目文案、pip 安装三分支结果页、页面栈（脚本/安装依赖/安装结果）与成功停留时长
  （install_success_hold）逐字不变；脚本经 ctx 的 request_* 冻结契约、scriptMenuDirty/
  scriptTablePrompt 信号接线不变。行为、外观、手感与 0.1.22 完全一致。

### 验证
- 18 项架构护栏全绿；`QT_QPA_PLATFORM=offscreen run_tests` 16 套全绿；
  `ctx_contract --check` 无幽灵字段；固定 seed 三场景（wander/demo/idle）逐帧对拍 differing=0；
  新增 test_script_host 覆盖帧外菜单/安装状态机。

---

## [0.1.22] - 2026-09-14（兼容门面收敛：6 个散落顶层门面合并为唯一 slime.legacy，行为/外观零变更）

> 历次重构留下的 6 个薄 re-export 门面（menu/renderer/demo/wander/interaction/eye）
> 合并为唯一兼容门面 `slime/legacy.py`；项目内部代码改为直接导入真身模块，不再
> 依赖兼容层。纯导入路径调整，固定 seed 三场景各 300 帧逐帧对拍 differing=0。

### Added
- **`slime/legacy.py`（唯一兼容门面，Layer2）**：集中 re-export 旧顶层路径的全部公开名
  （SlimeMenu / SlimeRenderer / EXPR_* / Demo / SEQUENCE / WanderController / 膜交互 /
  眼睛函数），附旧路径→真身模块对照表；只许 re-export、禁止逻辑回流。

### Changed
- **Refactor**：`slime_ball.py` 与测试（test_smoke/test_wander）改为直接从真身模块导入
  （`render.compositor`、`ui.menu.view`、`behavior.*`），内部不再经过任何兼容门面。
- 架构护栏：LAYER0 去掉 `menu`、LAYER2 去掉 interaction/renderer/eye/demo/wander 并登记
  `legacy`；原 `test_slime_menu_module_is_reexport_facade` 改为
  `test_legacy_module_is_reexport_facade`（盯 legacy 纯 re-export，并断言 6 个旧门面不得回流）。

### Removed
- 删除 6 个散落顶层门面：`slime/menu.py`、`slime/renderer.py`、`slime/demo.py`、
  `slime/wander.py`、`slime/interaction.py`、`slime/eye.py`（`slime/` 顶层 .py 由 20 减到 14）。

### 兼容性
- 旧 `from slime.menu/renderer/demo/wander/interaction/eye import ...` 统一改走
  `from slime.legacy import ...`；项目内部已全部使用真身路径。行为、外观、数值与 0.1.21
  完全一致（逐帧对拍 differing=0）。

---

## [0.1.21] - 2026-09-14（行为层收编 · 方案 C：新增 slime.behavior，shapes 瘦身为纯几何，行为/外观零变更）

> 状态机编排之后的全部主动行为统一收编进新建的 `slime/behavior/`（Layer2），
> `slime/shapes/` 瘦身为纯几何库（Layer1）。目标：加新动效/形变/控制器只改
> behavior 包、不改 `slime_ball.py`。固定 `random.seed` 逐帧对拍 600 帧×3 场景
> （wander/demo/idle）与 0.1.20 完全一致；分 D0–D6 七阶段独立提交，每阶段回归全绿。

### Added
- **`slime/behavior/` 行为层整包**：`host.py`（BehaviorHost 统一 update 编排 + 控制器互斥）、
  `expression.py`（表情唯一收口，合法值兜底）、`effects.py`（原 interaction）、`eye.py`、
  `springs.py`（原主窗口 `_smooth_springs`）、`busy_wave.py`（原主窗口 `_update_busy_wave`），
  以及 `body/`（deform+path，原 shapes/deform.py、shapes/path.py）与
  `controllers/`（demo+wander，原 demo.py、wander.py）。
- **`docs/BEHAVIOR_GUIDE.md`**：包结构、分层与相对导入层级、一帧行为链固定顺序、
  五类扩展点（动效/形变/控制器/状态/表情）、主窗口保留契约与已知技术债。
- **`test_expression.py`（新增第 15 套回归）**：合法值透传、非法/缺失值回退、幂等；
  接入 run_tests.sh/.bat。

### Changed
- **Refactor**：`shapes/deform.py`、`shapes/path.py` 迁入 `behavior/body/`（删除死列表
  `DEFORM_PIPELINE`），`shapes/` 仅保留 geometry/boolean；旧 `demo/wander/interaction/eye.py`
  改为薄 re-export 门面（兼容旧 import 路径，对象身份一致）。
- **Refactor**：主窗口 `SlimeBall` 方法 61→59、行数 809→760（护栏上限 61/811，只减不增）；
  `_tick` 收敛为「前置 / behavior.update + particles.update / 后置缓存」三段；
  `set_busy/_start_demo/_toggle_wander` 方法名保留、方法体委托 BehaviorHost。
- 架构护栏 `LAYER2` 集合登记 `"behavior"`（本版本唯一护栏阈值外改动，其余 16 项与阈值不动）；
  重新生成 `docs/ctx_contract.md`（读者模块标签随 behavior 收编更新）。

### 兼容性
- 旧导入路径 `slime.demo / slime.wander / slime.interaction / slime.eye` 经门面继续可用；
  `slime.shapes.deform / slime.shapes.path` 已移除（按计划不设门面），统一改走
  `slime.behavior.body`。行为、外观、数值与 0.1.20 完全一致（逐帧对拍 differing=0）。

---

## [0.1.20] - 2026-09-06（绘制与界面体系化 · 阶段 C：ui 菜单黑盒化，行为/外观零变更）

> 第三阶段：菜单（含球内表单共用外观/布局）按「黑盒模块 + 联邦配置」重构。
> 配置取消数字编号、字段名即身份，模块自有配置就近落在 `slime/ui/`。
> 本版本同时收录阶段 A（gfx 通用绘制地基，tag stage-gfx）与阶段 B（大身体
> 渲染管线化，tag stage-render）；阶段 C 结束打 tag stage-ui-menu。

### Added
- **U-C1 `slime/ui/config.py` 配置切片（纯新增、零接线）**：`UIConfig = UILayout(几何/时序/行为,
  14 字段) + UITheme(外观皮肤, 20 字段)`，承接旧 SlimeConfig 的菜单 9xxx 与表单 15xxx 共 34 项；
  去数字编号，每个字段下一行注释说明「改它会改变什么」，`__post_init__` 按原 SettingSpec 范围
  钳位（默认值在范围内、对现状零影响），提供 to_dict/from_dict（键=字段名，颜色 JSON 友好）。
- **`test_ui_config.py`（新增第 6 套回归）**：34 字段默认值与旧扁平配置逐项对拍、钳位、dict 往返；
  源码护栏——每字段下一非空行必须是 `#` 注释、切片代码不得引用 SettingSpec/metadata、不得 import
  PySide6 或 slime.config。接入 run_tests.sh/.bat 与 pyproject testpaths。
- 架构护栏把 `slime.ui` 登记为 Layer0（同 gfx/menu：只用 QtCore/QtGui、禁 QtWidgets、只向下依赖）。

### Refactor
- **U-C2 聚合根组合 ui 切片 + 兼容门面**：SlimeConfig 删除 34 个菜单/表单扁平字段，改为持有
  `self.ui: UIConfig`；旧 `cfg.menu_* / cfg.form_* / cfg.table_in_slime` 经 `_LEGACY_UI_ALIASES`
  的 `__getattr__/__setattr__` 代理到 `cfg.ui.layout/theme`（读写均不断，含菜单循环切文字主题/加粗）。
  SETTINGS 删除 9xxx/15xxx 共 34 条数字 SettingSpec（236→202），数字编号退场。
- 双写护栏演进：顶层字段（除聚合切片 `ui`）== SETTINGS 键；ui 切片字段不与顶层撞名；
  兼容门面必须恰好覆盖切片全部 34 字段（漏一即红）；剩余编号仍全局唯一升序。
- test_smoke 把原 9017 注册断言改为「编号已退场 + 值迁入 ui.theme 且旧门面等价」。
- **U-C3 门面等价对拍**：test_ui_config 新增 `test_legacy_facade_read_write_equivalence`，
  对 34 字段逐一验证「旧扁平名读==切片读、经旧名写穿透到切片、写切片反映到旧名」，并校验
  ui 切片逐实例独立、未知属性仍抛 AttributeError。
- **U-C4 生产读取点全部改道 `cfg.ui.*`**：menu/form_view/panel_base/menu_builder/slime_ball
  及身体形变 interaction·shapes.path、eye/states 共 10 个文件、77 处旧扁平访问改为
  `cfg.ui.layout/theme.*`；生产代码再无旧扁平名读取（仅 config 兼容门面与测试保留）。
- **12003 `menu_close_threshold` 降级为模块常量** `panels.panel_base.CLOSE_EPSILON=0.001`
  （menu/form_view 共用），同步删除其 dataclass 字段与 SettingSpec（SETTINGS 202→201）。
- 同一会话内 U-C3↔U-C4 离屏 12 状态抓图逐像素 IDENTICAL（总差异 0），读取改道外观零变更；
  与更早会话所留 grabs_baseline 的 1/255 级差经同环境对照确认为离屏渲染器跨会话漂移，非本次改动。
- **U-C5 删除兼容门面，菜单/表单配置达成单一真相源**：移除 SlimeConfig 的
  `_LEGACY_UI_ALIASES` 与 `__getattr__/__setattr__` 代理及多余 typing 导入；菜单/表单只经
  `cfg.ui.layout/theme.*` 读写，旧扁平名访问现按标准语义抛 AttributeError。
- 测试同步定型：test_ui_config 改为「34 默认值锁定 + 聚合根接线/无旧名」（删门面穿透用例）；
  架构护栏改为「类上不得再留别名表、旧名必须 AttributeError」（变异可红）；test_smoke 直接断言切片。
- 像素基线随当前离屏环境重刷（旧会话基线另存 grabs_baseline_s1）；本环境跨进程存在 ≤1/255
  抖动，像素门禁以「最大通道差 ≤1」为准，真实视觉改动会产生数十~上百级差（本次 09 阴影态即据此
  抓到仓库外抓包工具仍写旧扁平名，已同步改 ui 路径）。
- **C0 菜单黑盒三端口（立端口、零行为变更）**：新增 `slime/ui/menu/` 子包与 `ports.py`：
  不可变输入快照 `MenuInput.from_context`（唯一允许触碰宿主 `_cursor_pos`/跨模块眼睛
  `eye_dx_screen` 的适配点，内部坐标公式逐字搬迁）、文字测量端口 `TextMeasurer` +
  `FontMetricsMeasurer` 适配器、输出意图词汇 `MenuIntent/MenuIntentKind`（C0 只定义，C4 发射）。
  menu.py 的 update 悬停 / target_size / 命中坐标 / 文字宽度改经端口，私有 `ctx` 伸手收敛；
  新增第 7 套回归 test_ui_menu_ports（快照公式/测量等价/意图/ports Layer0 纯净度 AST 护栏）。
- **C1 样式级联内核 `slime/ui/style.py`（纯数据、零 Qt，只建内核未接绘制）**：`PseudoState`
  (normal/hover/pressed/disabled) + `Cascade.resolve/compute_style`，实现 defaults < parent 继承
  < theme.normal < theme.伪状态 < inline 五层合并、伪状态回退、结果独立不污染源；schema 预留 class。
  `menu_item_cascade(UITheme)` 把现状文字色/alpha/描边/投影/排版组织成规则（hover 只覆盖色与 alpha、
  其余继承，stroke 门 = enabled 且 width>0），单测逐项对拍现状取值。新增第 8 套回归 test_ui_style
  （优先级/回退/继承/独立/适配器对拍/零 QtGui AST 护栏）。绘制层 C5 才消费，本步外观不变。
- **C2 菜单结构模型 `slime/ui/menu/model.py`（零 Qt）**：`MenuKind`(ACTION/SUBMENU/BACK)
  收编魔法字符串 'submenu'/'back'，`BACK_LABEL` 收编「← 返回」；`MenuNode`(kind/label/callback/
  children，预留 class_ 与 leading/trailing 三段槽) + `MenuNode.from_legacy` 兼容旧
  (label,payload) 元组；`MenuModel` 持有节点树/页面栈/hover/busy，实现进入子菜单/返回/程序化
  跳转/原地换页/按标题路径重建根。SlimeMenu 持 model，结构与导航方法一行委托、对外签名冻结，
  busy/hover_index/_page_stack 改委托属性；动画与绘制不变。新增第 9 套回归 test_ui_menu_model。
- **C3 通用三段槽盒模型 `slime/ui/box.py`（零 Qt）**：`panel_half_size` 收编面板半宽/半高公式，
  `RowLattice` 统一行矩形/文字槽/命中行号（leading·label·trailing，屏幕宽内部除一次 S），
  无图标时文字槽=整行、水平居中同现状。SlimeMenu 的 target_size/_hit_test/draw_text 改由盒模型
  计算，命中与绘制共用同一行矩形来源、屏幕↔内部只换算一次。新增第 10 套回归 test_ui_box。
- **C4 菜单交互/动画控制器 `slime/ui/menu/controller.py`（零 Qt、零绘制）**：`MenuController`
  收编开合缓动、显示尺寸缓动吸附、悬停阈值、点击分发（子菜单/返回/叶子 keep_open/禁用/点外关闭/
  忙碌吞点击）与硬关闭；动画量 open_amount/closing/_disp_* 迁到控制器，SlimeMenu 退为边界适配
  薄视图（ctx→MenuInput/MenuGeometry、消费 CLOSED_FINISHED 意图恢复快照，帧内「先缓动后悬停」
  顺序逐字保留）。乙表魔法数正名集中定义：OPEN_CLOSED/OPEN_FULL/HOVER_NONE/ACTIVE_EPSILON/
  DRAW_MIN_OPEN/SIZE_SNAP_EPSILON（ACTIVE_EPSILON 复用 panel_base.CLOSE_EPSILON，绘制门 0.01
  独立不合并）；slime_ball 演示入口三行直写改为 `menu.hard_reset()`（811→809 行）。ports.py 的
  QFontMetrics 收敛到 TYPE_CHECKING，运行时零 Qt。新增第 11 套回归 test_ui_menu_controller
  （14 例纯逻辑，无需 QApplication）；test_ui_box 补 M2.4「box 行矩形↔panel_base 中心/半尺寸/
  屏幕避让」对拍。十一套回归全绿，12 态抓图最大通道差 ≤1。
- **C5/M3.1 菜单绘制层 `slime/ui/menu/menu_paint.py`（真正消费 C1 样式内核）**：纯数据规划
  `row_pseudo/resolve_menu_styles`（每行伪状态→独立满额样式表，hover 只覆盖文字色/alpha、其余
  继承）+ `shared_effects`（normal 基线统一构建描边笔/投影，alpha=满额×开合度）+ `paint_menu_text`
  （盒模型行槽→gfx 文字路径→投影/描边/填充三件套，绘制门 DRAW_MIN_OPEN、icon_widths 为 C8 预留）。
  SlimeMenu.draw_text 退为组装几何/字体/级联表后的一行委托（M3.2：overlay 仍调 menu.draw_text、
  签名不变），删除私有 _centered_text_path 与手写取色样板。新增第 12 套回归 test_ui_menu_paint
  （样式对拍/解析独立/共享效果/绘制门不碰 painter/离屏真画/源码边界）。十二套回归全绿，12 态抓图
  最大通道差 ≤1。
- **C6/M3.5 `slime/menu.py` 降为 re-export 门面**：SlimeMenu 实现迁入菜单黑盒
  `slime/ui/menu/view.py`（Qt 薄视图，相对导入层级同步调整），`slime/menu.py` 只剩
  `from .ui.menu.view import SlimeMenu`；`from slime.menu import SlimeMenu` 名字/路径冻结，
  `slime.ui.menu.SlimeMenu` 与门面为同一类。12 态抓图最大通道差 ≤1，十二套回归全绿。
- **C7 overlay 面板宿主化**：新增 `panels.panel_protocol.OverlayParticipant`
  （overlay_active/overlay_paint），SlimeMenu（draw_text 保留为冻结名别名）与
  FormController 各自实现「是否占据叠加层 + 自绘」；`render/overlay.py` 删除写死的
  `if form else menu` 类型分支，改为按优先级（表单→菜单）轮询第一个激活者自绘，未来新面板
  只需实现协议并登记。新增第 13 套回归 test_overlay_host（纯逻辑，无需 QApplication）。
  13 态相关抓图最大通道差 ≤1，十三套回归全绿；form 仅复用内核、行为不变、不复刻。
- **C8/C-3 主题闭环（默认不带图标）**：新增零 Qt 的 `slime/ui/menu/icons.py`
  （frozen IconTheme + 现成实例 ICON_THEME），图元**只按名引用 gfx.glyphs 注册表**、
  不新建任何 ui 私有图形：返回行 leading=arrow_left、子菜单 trailing=chevron_right、
  `class_='demo'` 演示项 leading=slime；menu_paint 消费主题（开放折线 stroke、闭合
  路径 fill，槽宽由主题推导，C5 的 icon_widths 降为显式覆盖）。主题**可选且默认不启用**：
  SlimeMenu.icon_theme 默认 None、不进 SETTINGS、UITheme 仍 20 字段，默认外观零变更；
  注入即出图标（测试锁定「无图→有图只增像素」），并验证文字颜色/加粗/字号走级联的
  热切换与 UITheme↔dict 往返保真（本批不做文件读写）。新增第 14 套 test_ui_menu_icons；
  十四套回归全绿，默认 12 态抓图最大通道差 ≤1。
- **C10 阶段收尾（分层护栏 + 文档 + tag）**：架构护栏新增 4 道且逐一变异可红——
  ui 通用层（config/style/box/__init__）禁止反向依赖 ui.menu、菜单纯内核
  （config/style/box + menu 的 model/ports/controller/icons）运行时零 Qt、
  slime/menu.py 必须保持 re-export 门面（禁类/函数回流）、render/overlay 不得回退
  form/menu 类型分支。全量 14 套回归（脚本系统 112 例）全绿，最终 12 态离屏抓图
  最大通道差 ≤1；阶段末打 tag `stage-ui-menu`。
- 六套回归全绿；离屏 12 状态抓图与基线逐像素 IDENTICAL（配置存储改道、外观零变更）。

### Docs
- DEV §2 目录树补 `slime/ui/`（config/style/box + menu 子包）、menu.py 改注门面、
  overlay 改注面板宿主；§3 Layer0 清单与依赖规则同步；新增 §3.3「ui 通用界面内核与
  菜单黑盒」（联邦配置/级联/盒模型/端口-结构-状态机-绘制-视图单向链/叠加层宿主化/零 Qt 清单）。

## [0.1.20 收录]（阶段 B：大身体渲染管线化，外观零变更，tag stage-render）

> 第二阶段：renderer 从「10 个 draw_* 硬编码」退为薄合成器，绘制顺序数据化为
> `slime/render/pipeline.BODY_LAYERS`（唯一真相源），方法体**原样搬迁**不改视觉。
> 离屏 12 状态抓图与 v0.1.19/阶段A 逐像素一致，五套回归全绿。

### Added
- **`slime/render/` 渲染管线包（Layer2）**：`layer.py` RenderLayer 协议（name/enabled/paint）；
  `pipeline.py` BODY_LAYERS 显式有序列表 + paint_body_layers；`compositor.py` SlimeRenderer
  薄合成器（内部画布生命周期+跑管线+最近邻 blit）；`overlay.py` blit 后活动面板叠加；
  `gradient.py`（形状感知渐变）/`edge_curvature.py`（边缘曲率）共享件；
  `layers/` 下 glow/background_refraction/body/refraction/glass_edge/specular/
  cursor_mirror/ripples/particles/face 共 10 层（face 收眼睛三形态并预留眉眼嘴挂点）。
- **架构护栏新增 `test_render_layers_no_cross_or_back_imports`**：层间禁横向依赖、禁反向
  依赖 pipeline/compositor（变异可红）；render 登记为 Layer2。

### Refactor
- `slime/renderer.py` 降为 re-export 门面，`from slime.renderer import SlimeRenderer` 名字与
  `render_frame(ctx, painter)` 签名不变；旧 draw_*/_shape_gradient/_estimate_edge_curvature
  原样迁入对应层/共享件（self.cfg→ctx.cfg，同一对象）。

### Docs
- DEV §2 目录树、§3 Layer2、§9.4、§10.2/10.3 与「新视觉层」落点改为指向 BODY_LAYERS 与 render/layers。

## [0.1.20 收录]（阶段 A：gfx 通用绘制地基，行为/外观零变更，tag stage-gfx）

> 接续 v0.1.19 主体打磨的「绘制与界面体系化」第一阶段：把横切的形状构造与绘制
> 原语沉淀为最底层 `slime/gfx/`。本阶段只做「搬 + 委托 + 去重」，不改物理手感、
> 不改任何视觉参数；`slime/script/` 与脚本宿主接口签名冻结不动。
> 离屏逐状态抓图（IDLE/DRAG/HANG/FALL/FLY/STICK/三表情/MENU/表单）与 v0.1.19 逐像素一致。

### Added
- **`slime/gfx/` 通用绘制地基（Layer0 最底，只依赖 QtCore/QtGui，禁业务 import）**：
  - `primitives.py`：零 ctx 路径原语 `prim_circle_path/prim_rect_path`（自 shapes.boolean 迁入）+ 新增 `rounded_rect_path/regular_polygon_path/triangle_path/squircle_path/polygon_path`；
  - `smooth.py`：`smooth_path` 自 physics 迁入（physics 保留 re-export，shapes 引用不变）；
  - `text_path.py`：`centered_text_path/aligned_text_path`，合并 menu 与 form_view 两份文字路径；
  - `pen.py`：`with_alpha/rounded_pen` 颜色与圆角笔工厂；
  - `paint_kit.py`：`paint_text_triplet` 收敛「投影→描边→填充」三件套；
  - `glyphs.py`：具名语义图元库 + 注册表（disc/ring/squircle/check/chevron_right/arrow_left/toggle_dot/slime 迷你史莱姆），本阶段只建库不接线；
  - `test_gfx.py`：纯函数单测（闭合性/边数/包围盒不越界/居中对齐/笔工厂/三件套/图元注册表）。
- **架构护栏新增 `test_gfx_is_layer0_pure_qt`**：gfx 只许 QtCore/QtGui、禁 QtWidgets、禁 gfx 之外的 slime 业务 import（变异可红）；gfx 登记为 Layer0。

### Refactor
- `shapes/boolean.py` 的圆形/矩形原语改为从 `gfx.primitives` re-export，`physics.py` 的 `smooth_path` 改为从 `gfx.smooth` re-export，外部 import 全部不变。
- `menu.py` / `form_view.py` 文字路径与「投影/描边/填充」改调 gfx；`renderer.py` 的 refract/glass_edge 圆角笔改走 `rounded_pen`，消除重复 RoundJoin/Cap 样板。

### Docs
- DEV §2 目录树、§3 分层新增 gfx 与 §3.2「gfx 通用绘制地基」约定（无状态原则、如何加原语/图元）。

## [0.1.19] - 2026-09-05（主体打磨，行为零变更）

> 本版本只打磨史莱姆主体（`slime_ball.py` 与 `slime/` 除 `script/` 外模块），
> 脚本子系统 `slime/script/` 与用户脚本 `scripts/` 一律不改；脚本宿主接口
> （`request_table/request_input/request_script_menu_refresh/script_cfg/…`）
> 只冻结契约、不改名字与签名。

### Added
- **test_architecture.py 主体架构护栏（阶段 0.2，纯静态 AST、无需 GUI）**：固化分层方向（Layer0 不依赖上层、依赖只能从高到低）、主体模块禁止 import `slime.script`、受维护代码内部 import 无环、Layer0 叶子禁 QtWidgets、config dataclass 字段集合 == SETTINGS.key 集合且编号唯一全局升序、ctx 无幽灵字段、slime_ball 行数/方法数只减不增、包内必须相对导入。经变异测试验证任一违规都会变红。
- **一键回归脚本 run_tests.sh / run_tests.bat（阶段 0.1）**：依次跑架构护栏、脚本系统、离屏漫游/表单、离屏冒烟并输出汇总，任一失败即非零退出。

### Refactor
- **显式面板协议 PanelProtocol（阶段 1.1，零行为）**：新增 `slime/panels/panel_protocol.py`（typing.Protocol，声明 open_amount/closing/is_active/open/close/update/target_size/display_size/screen_offset/shape_center/eye_position），SlimeMenu、FormView 显式继承声明实现，`active_panel()` 返回类型标注为 PanelProtocol，消除隐式鸭子协议。
- **球内表单控制器外迁（阶段 1.2，行为零变更）**：新增 `slime/panels/form_controller.py`，把表单生命周期、单个复用 QLineEdit 覆盖层、确认/取消/命中分流、跨线程同步（Signal+threading.Event / QEventLoop）与原生兜底对话框（原 `_ScriptTableDialog`→`ScriptTableDialog`）整体从 slime_ball 迁出为 FormController；scriptTablePrompt 信号仍留主窗口并 connect 到控制器；`request_table/request_input` 名字/入参/返回冻结不变，主窗口只留一行委托；slime_ball 由 1317 行降到 1015 行。
- **帧渲染与设置菜单归位（阶段 1.3，行为零变更）**：内部画布逐层绘制→FastTransformation 放大→面板文字叠加的显式序列收进 `SlimeRenderer.render_frame(ctx, screen_painter)`，paintEvent 只留 QPainter 生命周期与 try/finally 释放缓存；新增 `slime/frame_sources.py` 承载真背景采集、系统光标降频抓取、本帧三级缓存释放；主体「设置」子菜单（演示/漫游/文字主题/菜单加粗）与文字主题纯逻辑外迁到新增的 `slime/menu_builder.py`，与「脚本」子菜单接线分开；slime_ball 由 1015 行降到 924 行。
- **脚本宿主接线集中隔离（阶段 1.5，纯移动零逻辑变更）**：slime_ball 内 18 个脚本相关方法（request_table/request_input/request_script_menu_refresh 入口、脚本菜单条目/动作、run/toggle/reload/error、缺依赖安装向导、打开脚本目录）集中到文件尾部单一「脚本宿主接线区」，与主体逻辑（初始化/面板菜单/表单委托/主体能力/鼠标状态机/帧循环）分区排列；AST 对比确认 62 个方法体零改动。阶段 1 收官，slime_ball 稳定在 924 行（基线 1317）。
- **capture.py 去除 QtWidgets 依赖**：叶子模块改用 `PySide6.QtGui.QGuiApplication`（screenAt/primaryScreen/platformName/processEvents 与原 QApplication 等价），满足「Layer0 叶子禁 QtWidgets」。
- **MenuSnapshot 单一化（阶段 2.1，P-4）**：新增 `slime/menu_snapshot.py`（SNAPSHOT_FIELDS/capture/apply/clear，7 字段表只此一份），mousePress、FormController、menu.close、_start_demo 四处重复的快照抓/还原/清空统一改调它。
- **reset_kinematics 统一物理复位（阶段 2.2，P-5）**：`states.reset_kinematics` 收敛 demo 每帧逐字段复位物理状态，demo 回到「只写意图字段」；主窗口一行委托；移除无引用的 `_form_confirm/_form_cancel` 薄委托。
- **鼠标状态迁移收敛（阶段 2.3，P-7）**：states 新增 begin_drag/open_menu/release_hang/release_drag 用户意图统一入口，鼠标事件不再直接 `self.state=...`，只表达用户意图；DEV §8.1 同步。
- **ctx 状态容器化（阶段 4，五簇由易到难，行为零变更）**：新增 `slime/containers/` 包，把散在 SlimeBall 上的字段按写者聚类收编为带注解 dataclass——4.1 `FrameCache`（帧缓存/帧来源 8 字段）、4.2 `EyeState`（眼睛 7）、4.3 `MembraneState`（膜/瞳孔/wake/涟漪 20）、4.4 `IntentFields`（demo/wander/brain 意图 13）、4.5 `KinematicState`（运动学/状态机 31，含 P-3 七字段共享写簇，最后做）。SlimeBall 以多继承混入 `containers.LegacyFields`，旧 `ctx.xxx` 名字经静态 property 委托到对应容器，**外部模块零改动**；ctx_contract 工具升级为可识别 mixin 基类声明。slime_ball 由阶段 3 的 884 行降到 811 行。
- **主体类型注解覆盖到 100%（阶段 3.1）**：slime/ 主体（除 script）全部函数形参与返回值补齐类型注解（基线约 7%），统一 `from __future__ import annotations` 字符串注解（零运行时开销），ctx 经 TYPE_CHECKING 引用组合根 SlimeBall；新增架构护栏 `test_body_annotation_coverage` 固化覆盖率 ≥90%（护栏 10→11 项），并让分层/叶子禁 QtWidgets/相对导入三条护栏忽略 TYPE_CHECKING 纯类型导入。
- **ctx 契约自动化（阶段 3.2）**：新增 `tools/ctx_contract.py`，AST 静态生成「字段→外部写者/读者」表到 `docs/ctx_contract.md`（--write 刷新、--check 查幽灵字段）；test_architecture 的幽灵字段护栏改为复用该工具的同一份扫描；DEV §6 的写/读映射不再手工维护、改为指向自动产物，仅保留概念分组与字段含义。
- **PanelBase 上提共享几何（阶段 2.4，P-6 后半，行为零变更）**：SlimeMenu 与 FormView 逐字相同的 display_size/screen_offset/shape_center/eye_position 收进新增 `slime/panels/panel_base.py`，两面板继承复用；尺寸缓动因吸附阈值差异仍留子类。阶段 2 收官，slime_ball 884 行/61 方法（基线 1317/69）。

### Removed / 阶段 5 抛光
- **死代码清理（5.1）**：删除被模块函数 `eye_offset_for_side` 取代、零调用的 `boundary.Hit.eye_offset`；移除未接线的 `FrameCache.end_frame`；`demo._reset_fields` 改直连 `intent.reset_shape_intent()`（意图复位收敛到容器）。
- **RELEASE 预留状态封存决策（5.2）**：确认不启用（启用会改手感，违背行为零变更），常量/updater/配置项保留但在状态分发表处显式标注「已封存、无入口」。
- **文档归并与版本对齐（5.3，D-4）**：散落根目录的 v0.1.12–v0.1.17 变更说明/重构说明统一归档到 `docs/history/`（附索引），CHANGELOG 成为唯一变更来源并补齐 0.1.15–0.1.18 摘要；`__version__` 与 pyproject 版本对齐到 0.1.19。

### Docs
- **文档回真（阶段 0.3，D-1/D-2/D-3）**：DEV/README 导入约定改为「包内相对导入、包外绝对导入」；DEV §2/§3 分层图更新为 shapes 包、补 eye.py/form_view.py，interaction 不再直接依赖 shapes（眼睛拆到 eye）；§3.1/§11.2 删除已不存在的 `ctx._spring()` 说法（states 直接用 physics.spring）；§18.6 demo 类型补 `dumbbell`；§17.11 测试表补架构护栏并校正脚本测试为 112 项。

---

## [0.1.18]
### Added
- 球内表单与 `request_input`：脚本请求输入时主体变形成圆角矩形面板内联编辑（详见 docs/history 与 SCRIPT_GUIDE，需主程序 >=0.1.18）。

## [0.1.17]
### Added
- 脚本缺第三方依赖时菜单内确认即自动 `pip install`（按脚本 pyproject dependencies、输出实时滚动显示在只读菜单、不弹命令行窗、右键可取消、装完自动重载）；安装时身体边缘顺时针忙碌行波反馈。详见 docs/history/变更说明_v0.1.17.md。

## [0.1.16]
### Added
- 菜单文字可读性：QPainterPath 路径化渲染，新增描边/投影/加粗/字体族（配置 9019–9028），右键菜单可循环切换文字主题。详见 docs/history/变更说明_v0.1.16.md。

## [0.1.15]
### Refactor
- 代码审查修复：`slime/shapes.py` 拆为 shapes 子包（geometry/deform/boolean/path + `__init__` re-export 兼容）；形变管线显式化为 DEFORM_PIPELINE；帧缓存 try/finally 生命周期管理。详见 docs/history/REFACTOR_NOTES_v0.1.15.md。

## [0.1.14] - 2026-09-02

### Added
- **脚本请求主线程弹「可编辑表格确认框」（能力3）**：新增 `ctx.request_table(title, columns, rows)`，供后台任务线程在主线程模态弹出可编辑表格并同步等待结果。`columns=[(key,表头,kind)]`，`kind` 为 `str`（只读）/`int`/`float`（可编辑，确认时按类型校验、非法弹提示并阻止关闭）；点「确认」返回编辑后的 `list[dict]`，点「取消」返回 `None`。内部经 `SlimeBall.scriptTablePrompt` 信号（AutoConnection 排队到主线程）+ `threading.Event` 阻塞 worker；已在主线程调用时直接同步执行，避免自死锁。新增内部类 `_ScriptTableDialog`（slime_ball.py）。

---

## [0.1.13] - 2026-09-02

### Added
- **脚本自定义任务菜单（能力1）**：tool 型脚本可选实现 `get_menu(ctx)` 返回动态菜单项、`on_action(ctx, action_id)` 处理动作；带自定义菜单的脚本在「脚本」页显示为 `▤ 名称`，点击进入独立的「选任务运行」子页面（菜单页面栈支持任意深度嵌套），无自定义菜单的旧脚本保持单击 `run` 不变（完全向后兼容）。
  - 长任务由主程序统一放入后台 daemon 线程池执行，脚本只写同步业务；同一脚本同一动作运行中自动禁用并标注 `⏳（运行中）`，防重入。
  - 动作开始/结束经 `SlimeBall.scriptMenuDirty` 信号（跨线程 AutoConnection）回主线程刷新任务页，`ctx.request_script_menu_refresh()` 可供脚本主动请求刷新；动作回调返回 `True` 停留在任务页。
  - tool 型脚本若实现了 `on_action` 可不再提供 `run` 入口（brain 仍必须有 `update`）；菜单项支持 `{"id","label","enabled"}`、`(id,label)`、`"id"` 三种写法，非法项自动过滤。
- **本地消息总线 MessageHub（能力2）**：新增 `slime/script/message_hub.py`，随主程序生命周期的单例式本地 HTTP 服务（默认 `127.0.0.1:18923`，仅本机可达、`X-Report-Token` 鉴权）。外部程序（如浏览器扩展）`POST /msg/<脚本id>/<通道>` 即可把消息路由给对应脚本的 `on_message(ctx, channel, payload)`；payload 自动按 JSON 解析、失败回退为文本。**懒启动/懒停止**：首个接收通道注册才监听，最后一个注销即关闭；端口占用只告警不影响主程序。脚本在 pyproject `[tool.slimel.script.receive] channels=[...]` 声明通道并实现 `on_message`，加载/卸载时自动注册/注销。
- `ScriptManager.shutdown()`：主程序退出时关闭消息总线与后台动作线程池。

### Changed
- 依赖缺失检查支持 **`pip名:导入名`** 语法，处理包名与顶层模块名不一致（如 `pycryptodome:Crypto`），缺失提示仍按 pip 名展示。
- `SlimeMenu` 支持禁用项：菜单项回调为 `None` 时点击无反应且不关闭菜单（用于运行中动作等不可点项）。
- `get_menu_items()` 输出新增 `custom_menu`、`running` 字段；`ScriptInstance` 新增 `has_custom_menu/has_on_action/running_actions/receive_channels/has_on_message` 字段。
- 主程序退出 `closeEvent` 增加 `script_mgr.shutdown()`。

### Fixed
- 修复菜单页面跳转时框体尺寸瞬间跳变（小圆角矩形突然变大矩形/反之）的问题：目标尺寸 `target_size` 随页项数与文字宽度突变，而展开系数不变，导致轮廓突变。新增逐帧缓动的显示尺寸 `display_size`（新增配置 9018 `menu_size_anim_speed`），轮廓/眼睛/文字/命中/膜变形统一读取平滑尺寸，页面切换与圆↔矩形切换均连续顺滑（约 0.2s 缓动到位）。
- 修复菜单展开后眼睛位置偏下、遮挡首行文字的问题：旧公式 `中心Y-半高×0.62` 使眼睛随菜单项数增多（半高增大）不断下移，扎进位置固定的文字区。改为以「矩形顶边 + 眼睛区高度 × 9008」定位，眼睛恒定落在顶部眼睛区（中心距顶边约 18px、与首行文字稳定留约 10px 间隙），不再随项数漂移；9008 `menu_eye_y_ratio` 语义改为「眼睛区内纵向比例(0~1，默认0.5居中)」并开放可调。
- 修复消息总线未实现 `do_OPTIONS`、浏览器对 `127.0.0.1` 发起 CORS/私有网络访问(PNA)预检时返回 501 的问题：所有响应补 `Access-Control-Allow-*` 与 `Access-Control-Allow-Private-Network: true` 头，OPTIONS 统一返回 204。
- 消息总线 403/404 响应体补充可读原因；浏览器扩展上报失败时打印具体状态码、响应体与针对性排查提示（403 token / 404 脚本未加载或旧版扩展路径 / 500 脚本异常），扩展启动时打印上报地址便于核对版本。

### Docs
- SCRIPT_GUIDE 新增「自定义任务菜单」「接收外部消息（消息总线）」两节与完整示例；DEV 新增对应设计章节；README 同步脚本能力说明。

---

## [0.1.12] - 2026-09-02

### Added
- **脚本编号槽位弹性扩容**：`SettingIDAllocator` 新增 `ensure_capacity()`，脚本声明的配置项数量超过当前槽位时自动扩容——优先原地向高地址扩展（编号不变），无法原地扩展时整体搬迁（base_id 变化并自动重建 SettingSpec）；槽位只扩不缩，避免配置项增减导致编号抖动。
- **脚本设置声明校验**：`registry.validate_settings_decl()` 在注册前校验，`local_key` 必须为非空且不含 `.` 的字符串、`vtype` 必须属于 `float/int/bool/str/color/tuple`；非法项跳过并告警、不占编号，不再静默生成坏 Spec。
- **敏感权限知情提示**：脚本声明 `filesystem/network/subprocess` 任一为真时，加载输出告警日志，菜单条目后追加 `!` 标记（知情式声明，运行时不做沙箱拦截）。
- 新增 `.gitignore`：忽略 `__pycache__/`、`*.pyc`、脚本运行期配置 JSON（保留 `.gitkeep`）、打包与测试缓存产物。

### Changed
- **熔断状态语义拆分**：原 `broken` 同时表示「加载期硬失败」与「运行期熔断」，现拆分为 `broken`（缺依赖/导入失败/入口缺失/编号失败，需刷新脚本列表恢复）与 `tripped`（brain 连续失败 5 次熔断，模块仍可用）；熔断 brain 菜单显示「[熔断] 名称（点击重启用）」，点击即可清除熔断并重新启用，修复了旧版熔断后 GUI 无法重启用的问题。
- **脚本子菜单操作不再关闭面板**：点击 brain 开关（含熔断重启用）后菜单保持打开并停留在「脚本」子菜单，✓/○ 标记即时刷新；`SlimeMenu` 新增 `replace_root()`（重建根菜单且按标题路径保持当前子页面），菜单项回调返回 `True` 表示保持面板，tool 执行/刷新列表等其余项行为不变（点击后关闭）。
- **entry 模块名改为相对脚本包根解析**：`entry="helper:run"` 现在正确指向脚本目录下 `helper.py`，`"a.b:func"` 指向子包模块；旧写法 `"<id>.helper:run"` 仍兼容；模块名为空或缺省仍指向 `__init__.py`。
- 脚本加载时序调整：`ScriptManager.load_all()` 提前到主窗口 `QTimer` 启动之前，保证 `on_load/on_enable` 钩子执行期间不会插入帧 tick。
- `get_menu_items()` 输出新增 `tripped`、`danger`、`permissions` 字段。
- 打包配置补全：wheel 的 package-data 新增 `scripts/*/*.py`、`scripts/*/*/*.py`，脚本拆分出的子模块能随包发布（旧配置只包含 `__init__.py`，与开发指南「可自由组织多模块」矛盾）。

### Fixed
- 修复单个脚本元数据值非法（如 `slot_size="xx"`）时异常会逃出加载流程、导致其后所有脚本都不加载的问题；`load_all` 增加最后防线，任何单脚本异常只记录并跳过。
- 修复脚本配置项数量超过 `slot_size` 时编号静默溢出、侵入相邻脚本编号段并产生重复设置编号的问题（现自动扩容，保证全局编号不重叠）。
- 修复 `entry="helper:run"` 时不报错却静默绑定到 `__init__.py` 同名函数的问题（现按相对包根正确解析，子模块缺失时明确标记加载失败）。
- 清理发布包中混入的 `__pycache__/*.pyc`，删除双后缀垃圾文件 `test_wander.py.py`。
- 修复 `SlimeConfig.pixel_scale` 默认值为 1、与设计文档（内部低分辨率画布 PIXEL=2）及 `test_smoke` 几何断言不一致的问题，默认值恢复为 2（窗口 1300²、球半径 36 屏幕像素对应内部半径 18、内画布 650²）。
- 修复 `test_wander` 引用 v0.1.10 已重构删除的 `_tentacle_cap_points`（现函数为 `shapes.prim_tentacle_path`，签名由 `(ctx,tc,cx,cy,R)` 改为 `(ctx,tc)`）导致测试无法运行的问题，并补回缺失的 `MENU/FALL` 状态导入。
- 修正 `test_wander.test_stick_detach` 法线方向假设错误：边界法线指向屏幕外，右墙应为 `stick_nx=+1`、向内弹离时 `fly_vx<0`（原用例误设 -1）。
- 修复 `pyproject.toml` 的 `build-backend = "setuptools.backends._legacy:_Backend"` 在标准 setuptools 环境无法构建 wheel/sdist 的问题，改为官方标准后端 `setuptools.build_meta`（已实测 wheel 与 sdist 均可构建）。
- 代码审查加固：`permissions/settings` 元数据声明非表时规整为空并告警（原会在菜单聚合时抛 AttributeError）；加载期硬失败（模块未导入）的 brain 不再能被 `toggle_brain` 绕过「需刷新恢复」直接启用；编号分配失败的脚本也保留原始 settings 声明，供加载末尾统一重建；`load_all` 末尾改为按最终编号统一重注册 Spec（幂等、与处理顺序无关）。

### Docs
- `SCRIPT_GUIDE.md` 全面更新：entry 相对包根规则、合法 vtype 集合、编号自动扩容与 slot_size、当前版本配置手改 JSON（暂无 GUI）、permissions 知情声明与菜单标记、tool 不熔断/brain 熔断后菜单重启用、多 brain 并行时后执行脚本覆盖同名字意图字段。
- `DEV.md` 同步脚本系统架构（模块职责、broken/tripped 状态机、加载时序、菜单保持机制、编号扩容流程）。
- `README.md` 同步脚本系统行为描述与三套测试命令；`pyproject.toml` 的 pytest `testpaths` 补入 `test_wander.py`，`pytest` 现可一次性收集全部测试。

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
