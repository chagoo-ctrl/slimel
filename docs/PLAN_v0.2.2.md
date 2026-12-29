# Slimel v0.2.2 推进计划

> 基线版本：0.2.1（2026-12-28 工程硬化完成；门禁 178 passed / 10 skipped，覆盖率 76%）
> 目标版本：0.2.2（主干）
> 定位：**代码级生产标准整改**。0.2.1 解决"工程化有没有"（lint/类型/测试/CI/依赖锁），
> 0.2.2 解决"运行时靠不靠得住"（并发、退出、资源、可观测性、信任边界）。
> 范围：仅主干。表情系统仍是独立 α/β 分支；不做语言内核替换。

---

## 0. 两轮审核结论

### 0.1 第一轮 · 视角：安全面 / 异常处理 / 进程执行

**已达标（保留，不回退）**
- 全部 `subprocess.Popen` 为列表参数、无 `shell=True`（hosts / service / installer / script_host）。
- 无裸 `except:`；更新链 SHA-256 / AES-GCM / zip-slip / 主机白名单 / 回滚齐全。
- 控制通道 token 用 `hmac.compare_digest`；单实例锁 + 控制通道双向可用。

**差距**

| 编号 | 位置 | 差距 | 严重度 |
|---|---|---|---|
| AUD1-1 | `slime/script/manager.py:52,297,1031` | 脚本在主进程 `exec_module`，`DANGER_PERMISSIONS` 只做菜单角标，注释明说"不做沙箱拦截" → 第三方脚本=主程序全权限 | 🔴 高 |
| AUD1-2 | `slime/script/message_hub.py:156-160` | 按客户端 `Content-Length` 直接 `rfile.read(length)`，无上限、不钳位 → 本地内存打爆 | 🟠 中 |
| AUD1-3 | `pyproject.toml:7` / `slime/__init__.py:22` / `slime-version.json:2` | 版本号三处硬编码；UA 已改动态读，但 `__version__` 仍写死 → 发版必漂 | 🟠 中 |
| AUD1-4 | `slime/vision/capture.py` 24% / `cursor_capture.py` 16% / `frame_sources.py` 55% | Windows 专属视觉路径 CI 零覆盖（`test_capture` 非 win32 skip） | 🟠 中 |
| AUD1-5 | `message_hub.py:153` | token 比较用 `!=` 非恒定时间（与控制通道不一致） | 🟡 低 |
| AUD1-6 | `manager.py:175,179` / `installer.py:95` | teardown 里 `except Exception: pass` 静默 | 🟡 低 |
| AUD1-7 | `manager.py` 回调路径 | `on_message` 在 HTTP 线程、`on_action` 在动作池线程，跨线程约定只写在文档里 | 🟡 低（并入 AUD2-4） |

### 0.2 第二轮 · 视角：并发 / 线程 / 资源生命周期

换个角度问三个问题：**线程生出来谁收尾？对象活到什么时候？退出时先关谁？**

| 编号 | 位置 | 发现 | 严重度 |
|---|---|---|---|
| AUD2-1 | `slime/panels/form_controller.py:168,239` | 脚本在 worker 线程请求表单时 `req.event.wait()` **无超时**；并发请求直接覆盖 `self.req`，前一个 event 永不 set；退出时无人放行。4 个 worker 被挂死后动作池彻底卡死；`ThreadPoolExecutor` 线程非 daemon，解释器退出时 join → **窗口已关、进程残留** | 🔴 P0 |
| AUD2-2 | `slime_ball.py:539-552` vs `591-598` | **退出路径分裂**：closeEvent 做 7 件事（capture/update/control/autostart/flush_config/script_mgr/guard），菜单「退出」和控制通道 `stop` 走 `QApplication.quit → aboutToQuit._cleanup`，只做 control.stop + guard.release | 🔴 P0 |
| AUD2-3 | `slime/script/config_store.py:174` | `flush(force=False)` 的 docstring 写"主循环定期调用"，**全仓无调用点**；`set()` 只标脏，配置仅在 closeEvent 落盘 → 走 quit 路径/崩溃/断电丢用户设置 | 🔴 P0 |
| AUD2-4 | `slime/script/manager.py:764-786` | `on_action(ctx,…)` 在 `ThreadPoolExecutor(4)` 线程里拿着整个 `SlimeBall`（主窗口）；除 `request_script_menu_refresh` 一个信号接缝外无主线程投递，脚本调任何 UI 都是跨线程碰 Qt | 🟠 P1 |
| AUD2-5 | 全局 | 只有 `slimel.update` 配了 RotatingFileHandler；script manager / capture / autostart / message_hub 的 logger 全无 handler，无 `sys.excepthook` / Qt message handler → 打包后现场故障完全看不到 | 🟠 P1 |
| AUD2-6 | `slime/vision/capture.py:290-300` | opacity 回退模式在 QTimer 回调里 `QGuiApplication.processEvents()`（嵌套事件循环→重入），可期间触发 paint/close/quit；`finally: setWindowOpacity(1.0)` 若窗口已销毁抛 RuntimeError。默认 `capture_mode="affinity"` 在非 Windows 被改成 opacity，即 Linux/macOS 默认走这条 | 🟠 P1 |
| AUD2-7 | `slime/render/compositor.py:43,52` | 每帧新建 650² 内部画布 + 1300² 放大结果两块 QPixmap（≈8.4MB/帧 ×60fps ≈ 500MB/s 分配释放）；0.2.1 只缓存了 lens/gradient/cursor | 🟠 P1 |
| AUD2-8 | `slime/script_host.py:273` | 无 receiver 的 `QTimer.singleShot(hold, lambda: …)`：安装成功后 1.5s 内用户翻页会被误 pop；窗口销毁后回调仍会碰已删对象 | 🟡 P2 |
| AUD2-9 | `slime/runtime/ipc.py:74,81,58,101` | 每连接无上限起线程；`recv()` 无大小上限；POSIX socket 在 `$TMPDIR` 固定名、`start()` 直接 unlink、默认 umask 权限；`stop()` 不 join 监听线程、不等在飞连接 | 🟡 P2 |
| AUD2-10 | `slime/runtime/single_instance.py:47,115` | Windows 用 `CreateMutexW(..., False, ...)` 从不拥有互斥量却调 `ReleaseMutex`（必失败且被忽略）；启动路径 `time.sleep(0.3)` 卡主线程 | 🟡 P2 |
| AUD2-11 | `manager.py:745-762,416` | 只有 `lifecycle=True` 的动作拿 per-script 锁；普通 `on_action` 可与 `unload_script` 的 `on_disable` / `reload_one` 并发执行 | 🟡 P2 |
| AUD2-12 | `slime/update/service.py:129-141` | `_busy` 主线程置 True、worker 线程 finally 置 False，无锁（理论竞态，最多多跑/漏跑一次检查） | 🟡 P2 |
| AUD2-13 | `slime/autostart/host.py:410` | 退出收尾在主线程同步调脚本 stop 钩子，无超时预算 → 钩子卡住窗口关不掉 | 🟡 P2 |

### 0.3 优先级汇总

- **Phase 1 · P0**：AUD2-1、AUD2-2、AUD2-3、AUD1-1（决策+默认边界）
- **Phase 2 · P1**：AUD2-4、AUD2-5、AUD2-6、AUD2-7、AUD1-2、AUD1-4
- **Phase 3 · P2**：AUD2-8 ~ AUD2-13、AUD1-3、AUD1-5、AUD1-6、AUD1-7

---

## 1. 分阶段推进

### Phase 1 · P0（会挂死进程 / 丢用户数据 / 权限边界） ✅

**AUD2-1 表单请求不再挂死线程** ✅
- 现状：`request_table` 非主线程路径 `req.event.wait()` 无超时；`open_in_slime_form` 直接 `self.req = req` 覆盖。
- 动作：
  1. `wait(timeout=FORM_WAIT_TIMEOUT)`（默认 300s，可配置）→ 超时记日志并返回 `None`；
  2. 同一时刻只允许一个在途表单：已有 `self.req` 时新请求排队（`deque`）或立即返回 `"BUSY"`（二选一，建议排队+上限 2）；
  3. 新增 `release_all_pending()`，在 `closeEvent` / `aboutToQuit` 里对全部在途 `req.event.set()` 放行，保证 worker 线程能结束；
  4. 在主线程 `_sync` 路径下，`QEventLoop.exec()` 同样响应窗口关闭（`closeEvent` 里 `loop.quit()`）。
- 实际：`FORM_WAIT_TIMEOUT=300s`（超时返回 None 并标 `req.abandoned`）；`MAX_PENDING_FORMS=2` 的 FIFO 队列，超限立即失败放行；`_prompt_active` 单一在途标记，`_resolve_form` / `finish_close_if_done` 收尾后 `_pump_pending()` 弹下一个；`release_all_pending()` 同时在 `shutdown()` 里调用并 quit 局部事件循环；所有 `_show_native_table_dialog` 入口（含异常回退）都走 `_release_prompt()` 收尾。测试：`test_form_controller_concurrency.py` 6 用例全过。

**AUD2-2 统一退出收尾（幂等 shutdown）** ✅
- 现状：closeEvent 与 aboutToQuit 各做一半；菜单「退出」、控制通道 `stop` 都走 aboutToQuit。
- 动作：抽 `SlimeBall.shutdown()`（`_shutdown_done` 标志保证幂等），顺序固定：
  `capture.stop → update_service.shutdown → autostart.shutdown → script_mgr.flush_config → script_mgr.shutdown → control.stop → guard.release`。
  `closeEvent` 与 `aboutToQuit` 都只调它；`__del__` 不碰。
- 实际：顺序为 `form_controller.release_all_pending → capture.stop → update_service.shutdown → control.stop → autostart.shutdown → script_mgr.flush_config → script_mgr.shutdown → guard.release`；`main()` 的 `_cleanup` 改调 `w.shutdown()`。测试：`test_shutdown.py`（幂等+顺序+closeEvent 走统一路径）。

**AUD2-3 脚本配置定期落盘** ✅
- 动作：`SlimeBall._frame` 按时间节流（每 ≥1s）调 `script_mgr.config_store.flush()`（`force=False` 自带 `SAVE_DEBOUNCE=1.0` 节流）；`flush_config()` 保留给退出。
- 实际：`_frame` 每帧直接调 `config_store.flush()`（空脏集 O(1) 返回、store 自带 1s 防抖，不额外记时间戳）；测试：`test_shutdown.py::test_frame_flushes_script_config_without_close`。

**AUD1-1 脚本信任边界显式化（决策项，建议先做 A）** ✅
- A（本版做）：进程内执行不变，但把"完全信任"写成硬契约——脚本目录默认不自动启用第三方脚本（开关默认关）；加载/启用时要求用户显式确认并记录来源；`SCRIPT_GUIDE.md` 顶部加信任声明；菜单角标改为文字"高权限"。
- B（不在本版）：子进程 + 受限 IPC 沙箱隔离。
- 实际：新配置 14012 `allow_third_party_scripts=False`（`config.py` + `settings_table.py`）；`BUILTIN_SCRIPT_IDS={emotion_cycle, particle_burst}`，非内置脚本在 `load_script` 入口即拦下（不 import、不 exec），记入 `blocked_scripts` 并在脚本菜单顶部显示「⚠ 第三方脚本已禁用…」；`ScriptManager(allow_third_party=...)` 由 `SlimeBall` 传入；敏感权限角标 `!` → 「［高权限］」（`test_script_system.py` 两处断言同步改）；`SCRIPT_GUIDE.md` 顶部加信任边界声明。测试：`test_script_trust.py` 5 用例（默认关 / 拦下且不执行 / 开启后加载 / 内置不拦 / 主程序接线与菜单提示）。

### Phase 2 · P1（跨线程、可观测、资源、读入上限、覆盖） ✅

**AUD2-4 主线程投递 API + 线程守卫** ✅
- 动作：给 ctx 加 `ctx.call_on_main(fn)`（复用现有 40ms 主线程泵或 `QMetaObject.invokeMethod` 排队）；`_submit_background` 的 `_job` 标记 worker 线程；对 UI 入口（`menu.*`、`set_busy`、`open_in_slime_form` 等）加线程断言——非主线程调用抛明确异常并记日志；`SCRIPT_GUIDE` 改为只允许 `call_on_main`。
- 实际：新增纯 stdlib `slime/script/thread_guard.py`（`ThreadAccessError`、`mark_action_worker/clear_action_worker/is_action_worker`、`assert_main_thread(api)`——仅动作 worker 线程被拦，主线程/普通线程放行）；`_submit_background._job` 入口标记、`finally` 清除；`invoke_action/invoke_autostart_action/invoke_autostart` 把 ctx 包成 `GuardedCtx`（`menu` 代理拦截 `add_item/add_submenu/clear/replace_root/goto_page/replace_page/pop_page/set_busy/open/close/toggle/hard_reset` 12 个变更入口，`set_busy` 过守卫；`request_table/request_input/request_script_menu_refresh` 作为 worker 允许接缝不拦）；`SlimeBall` 新增 `callOnMain = Signal(object)` + `call_on_main(fn)`（主线程同步、后台线程信号排队）+ `_run_on_main`（异常只记日志）；`set_busy` 入口加 `assert_main_thread`。`SCRIPT_GUIDE.md` 新增 §6.3「线程模型」，`DEV.md` §17.8/17.10 同步。测试：`test_thread_guard.py`（worker 越线调 `set_busy`/`menu` 抛 `ThreadAccessError`、主线程放行、`call_on_main` 主线程同步/后台排队、回调异常不崩）。

**AUD2-5 统一日志与崩溃记录** ✅
- 动作：新增 `slime/logging_setup.py`，启动时给根 logger 装 `RotatingFileHandler`（`logs/slimel.log`，5MB×3，UTF-8）；`sys.excepthook` / `threading.excepthook` 写同一文件；可选 `faulthandler` 指定文件。
- 实际：`setup_logging(root=None, *, level=INFO, max_bytes=5MB, backup_count=3) -> Path`（幂等、handler 打标记复用、不依赖 stderr、不抢 `slimel.update` 自带 logger）；`install_excepthooks()` 安装并链式调用原 `sys.excepthook` / `threading.excepthook` / `sys.unraisablehook`，traceback 经 `slimel.crash` 落同一日志；`enable_faulthandler()` 写 `logs/faulthandler.log`（句柄模块级保活）。`slime_ball.main()` 按 `setup_logging → install_excepthooks → enable_faulthandler` 接入；`test_architecture.py` 将 `logging_setup` 登记为 Layer0（纯 stdlib）。测试：`test_logging_setup.py` 6 用例（文件/handler 参数、幂等、traceback 落盘、线程异常、faulthandler）。

**AUD2-6 抓屏不做嵌套事件循环** ✅
- 动作：`_grab` 加 `_grabbing` 重入保护；`opacity` 分支对 `_window.setWindowOpacity` 包 `try/except RuntimeError`，`stop()` 后直接返回不恢复透明度；`sip`/窗口存活检查用 `shiboken6.isValid`（或捕获 RuntimeError）。独立抓帧线程留 0.2.3。
- 实际：`slime/vision/capture.py` 新增 `_grabbing` 重入标志与 `_running` 运行标志；`_window_alive()` 懒导入 `shiboken6.isValid`（不可用回退 try/except RuntimeError）；`processEvents` 后复查 `_running`/窗口存活，已 stop/已销毁直接放弃本帧不恢复透明度；`finally` 恢复 `1.0` 仅在仍运行且窗口存活时执行并包 `RuntimeError`；`grabWindow` 也包 RuntimeError。测试：`test_capture_logic.py`（重入不重复抓帧、processEvents 期间 stop 不恢复 1.0、setWindowOpacity 抛 RuntimeError 不崩、正常抓帧恢复）。Windows 手工回归见 `docs/qa_windows_checklist.md`。

**AUD2-7 合成器缓冲复用** ✅
- 动作：`SlimeRenderer` 持有 `self._buf`（IW×IH）与 `self._scaled`（window 尺寸），尺寸变化才重建；`render_frame` 每帧只 `fill(transparent)` 再画；`scaled` 改成 `painter.drawPixmap(target_rect, buf)` 保持最近邻语义（需验证一致）。
- 实际：`compositor.py` 新增 `_ensure_buf`/`_ensure_scaled`（尺寸不符含首次才重建，QPixmap 在 `render_frame` 懒创建）；每帧 `buf.fill(transparent) → paint_body_layers`，`scaled.fill(transparent) → QPainter`（关 Antialiasing 与 SmoothPixmapTransform）`drawPixmap(0,0,w,h,buf)`，再 blit 并叠加 overlay。测试：`test_compositor_buffer.py` 5 用例——稳态两块缓冲 identity 不变、几何变化按需重建、IDLE 身体层与 MENU overlay 分别与旧算法（每帧 new + `scaled(FastTransformation)`）逐像素 SHA-256 一致、稳态每帧 QPixmap 构造 2→0。

**AUD1-2 消息总线读取上限** ✅
- 动作：`Content-Length` 钳位（非数字/负值→0；> 1MB → 413 并直接返回，不读 body）；读取用 `rfile.read(min(length, MAX))`。
- 实际：`message_hub.py` 新增 `MAX_BODY_BYTES = 1_048_576`；非法/负长度按 0；超上限直接 `_reply(413)` 不读 body；正常读取 `rfile.read(min(length, MAX_BODY_BYTES))`。测试：`test_message_hub_limits.py` 7 用例（10MB 声明→413 且随后正常 200、非法长度 abc/-5/12x、正好 1MiB 可读、token 403/200）。

**AUD1-4 Windows 视觉路径覆盖** ✅
- 动作：把 `capture.py` 中不依赖 Win32 的纯逻辑（DPR 归一化、裁剪钳位、降级决策）抽成跨平台纯函数并补单测；补一份 `docs/qa_windows_checklist.md` 手工回归清单（affinity/hack/opacity/off 四模式）。
- 实际：抽为模块级纯函数并在 `__init__/start/_grab/sample_global` 真实调用：`normalize_frame_size(w, h, dpr)`、`clamp_crop_rect(x, y, w, h, frame_w, frame_h)`、`resolve_effective_mode(requested, platform, fallback_on_unsupported)`、`decide_affinity_fallback(pref)`；`test_capture_logic.py` 35 用例跨平台可跑（不 skip）；`docs/qa_windows_checklist.md` 覆盖 affinity / affinity+hack / 回退 off / 回退 opacity / opacity / off 六组场景 × Win10/Win11 × 100%/125%/150% 缩放逐条勾选。

### Phase 3 · P2（清理与收口） ✅

| 编号 | 动作 | 实际与验收 |
|---|---|---|
| AUD2-8 ✅ | `singleShot` 绑 receiver（`QTimer(self)` 或 `singleShot(ms, ctx, ...)`）；回调先判 `menu.stack[-1][0] == "安装结果"` 再 pop | `script_host.py` 改 `self._hold_timer = QTimer(parent=ctx)` 单次定时器（引用保活、重复进入先停旧），`back_to_script_page` 读 `ctx.menu.model.stack[-1][0] == "安装结果"` 才 pop；`test_script_host.py` 接缝适配 + `test_thread_guard.py` 覆盖翻页不误 pop |
| AUD2-9 ✅ | 控制通道：连接数上限 16；`recv` 上限 64KB；POSIX socket 放 0700 子目录（或 `os.chmod(0o600)`）；`stop()` join 监听线程 timeout=1 | `ipc.py`：`MAX_CONNECTIONS=16`（超限回 `BUSY` 关闭）、`MAX_MESSAGE_BYTES=65536`（双端 `recv_bytes(64KB)+pickle.loads`，超限/坏数据回 `BAD_REQUEST`/ControlError）、`$TMPDIR/slimel-<uid>/` 0700 私有目录 + socket 0600（unlink 前校验 `S_ISSOCK` 与父目录）、`stop()` 自连接唤醒 accept + join 1s + 在飞连接 1s 预算 + 清理 socket；`test_runtime_hardening.py` 6 用例 |
| AUD2-10 ✅ | Windows：`CreateMutexW(..., True, ...)` 或不调 `ReleaseMutex`；0.3s 等待改重试若干次 | `single_instance.py`：`CreateMutexW(None, True, name)` 初始拥有，183 已存在句柄只 `CloseHandle` 不 `ReleaseMutex`，重试成功句柄才记自有；`_MUTEX_RETRY_ATTEMPTS=5 × 0.06s`；POSIX 分支不变。Windows 真机需按清单手测（二次启动被拒、退出后可再启） |
| AUD2-11 ✅ | `unload_script`/`reload_one` 前等该脚本 `running_actions` 清空（带超时）或统一 per-script 锁 | `manager.py`：`ACTION_DRAIN_TIMEOUT=5.0`；`unload_script(..., drain_timeout=...)` 在 `on_disable`/自启 stop 之前轮询排空 `running_actions`，超时 warning 继续，当前线程即该脚本 worker 时跳过避免自等死锁；`reload_one` 经 `unload_script` 同样排空；`test_script_lifecycle.py` |
| AUD2-12 ✅ | `_busy` 改主线程置位，worker 只发信号，`_on_check/_on_check_failed` 里清 | `service.py`：`check_now` 主线程置 `_busy=True` 再 submit；worker 只 emit（emit 失败用 `QTimer.singleShot(0, self, ...)` 兜底回主线程）；`_on_check`/`_on_check_failed` 第一行 `_busy=False`；`test_update_service_busy.py` 4 用例 |
| AUD2-13 ✅ | 退出 stop 钩子放后台线程 + `join(总预算 5s)`，超时记日志继续退出 | `autostart/host.py`：`STOP_BUDGET_SECONDS=5.0`，`shutdown(ctx, budget=5.0)` 每钩子 daemon 线程并发执行，统一 deadline 逐个 join，超时记 warning 继续；`test_autostart_shutdown.py` 5 用例 |
| AUD1-3 ✅ | `__version__` 从 `slime-version.json` 读（或构建期注入），`pyproject` 版本加一致性校验测试 | `slime/__init__.py` 新增 `_read_version()` 读项目根 `slime-version.json`（缺失/损坏回退 `0.0.0` 并 warning）；`pyproject.toml`/`slime-version.json`/`__version__` 三处均为 `0.1.34`；`test_version_consistency.py` 5 用例守一致性 |
| AUD1-5 ✅ | `message_hub.py:153` 改 `hmac.compare_digest` | 两侧统一 encode UTF-8 后 `hmac.compare_digest`；`test_message_hub_limits.py` 覆盖 token 403/200 |
| AUD1-6 ✅ | `except Exception: pass` → `logger.debug(..., exc_info=True)` | `manager.shutdown` 两处 + `installer.cancel` 一处改 `logger.debug(..., exc_info=True)`，两文件 grep 无静默 pass |
| AUD1-7 ✅ | 并入 AUD2-4 线程守卫 | 线程模型写入 `SCRIPT_GUIDE.md` §6.3 与 `manager.py`/`thread_guard.py` docstring，`DEV.md` 同步 |

---

## 2. 门禁与验收

- 既有门禁保持全绿：`ruff check .` / `ruff format --check .` / `mypy slime/ slime_ball.py` / `tools/ctx_contract.py --check` / `test_architecture.py` 18/18 / `pytest --cov-fail-under=75`。
- 基线：0.2.1 终态 178 passed / 10 skipped，覆盖率 76%；Phase 1 完成后 192 passed / 10 skipped，覆盖率 75.94%；
  **Phase 2 + Phase 3 全部完成后 287 passed / 10 skipped，覆盖率 78.09%**（目标 ≥ 78% 达成）。
- 新增测试（Phase 1）：`test_form_controller_concurrency.py`（6）、`test_shutdown.py`（3）、`test_script_trust.py`（5）。
- 新增测试（Phase 2/3，共 95 例，已加入 `pyproject.toml` `testpaths`）：`test_thread_guard.py`、`test_script_lifecycle.py`、`test_logging_setup.py`（6）、`test_capture_logic.py`（35）、`test_compositor_buffer.py`（5）、`test_message_hub_limits.py`（7）、`test_runtime_hardening.py`（6）、`test_update_service_busy.py`（4）、`test_autostart_shutdown.py`（5）、`test_version_consistency.py`（5）、`test_update_backup_service.py`（8）。
- 文档：`CHANGELOG.md` 0.2.2 段已增 Phase 2/3 条目；`SCRIPT_GUIDE.md` 新增线程模型；`DEV.md` §17.8/17.10 同步；新增 `docs/qa_windows_checklist.md`。
- 真机待办：Windows 现场按 `docs/qa_windows_checklist.md` 回归四模式抓屏 + 单实例二次启动/退出再启 + 退出慢钩子 5s 预算。

## 3. 非目标（本版不做）

- 表情系统（α = 数据驱动运行时 / β = 最简编辑器，独立分支）。
- 语言内核替换（之前评估已否决）。
- 脚本子进程沙箱（仅做契约与默认禁用，方案 B 留给后续）。

## 4. 版本节奏建议

- 0.2.2：Phase 1 + Phase 2 完成即发。
- 0.2.3：Phase 3 与抓帧线程化。