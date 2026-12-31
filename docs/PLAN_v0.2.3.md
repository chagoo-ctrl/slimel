# Slimel v0.2.3 推进计划

> 基线版本：0.2.2（2026-12-29；门禁 287 passed / 10 skipped，覆盖率 78.09%，ruff/mypy 0，ctx 契约 128 名，test_architecture 18/18；CI py3.10–3.12 全绿）
> 目标版本：0.2.3（主干）
> 定位：**脚本管理可见化**——把 14012「允许第三方脚本」与脚本的启停 / 删除从"手改配置文件、手删目录"抬到「设置 → 脚本管理」界面。
> 范围：仅主干；不回退 14012 默认关；不做脚本沙箱、不做在线脚本市场。
> 工作量口径：S ≤1h · M 1–3h · L >3h（含测试，不含真机等待）

---

## 0. 本轮输入与结论

### 0.1 用户需求：设置 → 脚本管理

14012「允许第三方脚本」默认关闭、升级后只加载内置 `emotion_cycle` / `particle_burst`——这个方向保留。问题是配置表只是声明，**菜单里没有任何编辑入口**：要开第三方脚本得手改 `user_prefs.json`；要停用某个脚本只能删目录；要删除脚本还会残留配置 JSON / 编号槽位 / 自启勾选。

0.2.3 在设置子菜单新增「脚本管理」子页，包含：

- **全局开关**：「允许第三方脚本」（14012）开 / 关，开启前有风险确认页；
- **逐脚本启停**：启用 / 禁用（持久化，重启保持）；
- **删除脚本**：二次确认，仅限第三方脚本（内置脚本只能禁用）；
- 附带：刷新脚本列表、打开脚本目录、状态可见（异常 / 缺依赖 / 被拦下）。

### 0.3 0.2.3 要达成的 3 个可验证目标

| # | 目标 | 0.2.2 现状 | 0.2.3 达标判据 |
|---|---|---|---|
| T1 | 14012 有界面入口 | 只能手改 `user_prefs.json` | 设置 → 脚本管理 → 点「允许第三方脚本」→ 确认后即时生效并落盘，重启保持 |
| T2 | 单脚本可启停 | brain 只能在「脚本」页停用；tool 无"禁用"概念 | 禁用后不加载（不 import、不进「脚本」菜单；重启保持）；再启用恢复且编号 / 配置不漂 |
| T3 | 脚本可删除 | 只能手动删目录，残留配置 / 编号 / 自启记录 | 两次确认后删除脚本目录并清配置 / 编号 / 自启 / 禁用记录；内置脚本与越界路径拒绝 |

---

## 1. 设计约束与级联影响（动手前先看）

> 与上版同风格：每条都说明"不按约束做会怎样"。

### C1 ⚠️ 架构护栏：业务进 manager，UI 进 script_host，builder 只加一行
- 证据：`test_architecture.py::test_script_host_is_the_only_script_bridge` —— `slime/script_host.py` 是唯一允许接触 `slime.script` 的主体模块，且只许 import `slime.script.installer`；引擎能力一律经 `ctx.script_mgr` 鸭子调用。
- **约束**：禁用 / 启用 / 删除 / 管理项 / 开关重载放 `ScriptManager`；页面构建、确认页、菜单回调放 `ScriptMenuHost`；`slime/ui/menu/builder.py` 只加一条 `("脚本管理", ("submenu", ...))`。不新增 import。

### C2 ⚠️ 老测试桩没有 `script_host`，builder 必须 getattr 兜底
- 证据：`test_refract_switch.py`、`test_autostart.py:580` 的 FakeHost 只有 `cfg` / `autostart`；`build_settings_submenu` 若直接 `host.script_host` 会 AttributeError 打挂两个既有测试文件。
- **约束**：`sh = getattr(host, "script_host", None)`，为 None 时不追加条目；新测试单独覆盖"有 script_host 时「脚本管理」出现在「开机自启动」之后"。

### C3 ⚠️ `replace_root` 按标题路径恢复栈——子页标题必须静态、逐字一致
- 证据：`slime/ui/menu/model.py:113-131` —— `replace_root` 用 `stack` 里的标题路径逐层在 root 找同名 `SUBMENU` 节点；任一层找不到即截断回退。
- **约束**：设置菜单里「脚本管理」标签固定为 `脚本管理`；管理页里每脚本子菜单标签固定为 `脚本·<name>（内置/第三方·type）`，**不得带 ✓/○/⚠ 状态前缀**（状态放子页第一行只读文本）；否则切换后 `replace_root` 在第 3 层匹配失败，页面弹回「设置」。

### C4 ⚠️ 删除脚本的安全边界
- resolve 后 `parent == script_dir.resolve()`；拒绝 `is_symlink()` / Windows junction（`realpath` 越界即拒）；拒绝 `BUILTIN_SCRIPT_IDS`。
- 顺序固定：先 `unload_script`（已在飞动作 drain + 停自启服务）→ 再 `shutil.rmtree`；rmtree 失败保留全部记录，结果页报原因，不做"删一半"。

### C5 ⚠️ 14012 开关三处同步 + 确认
- `cfg.allow_third_party_scripts` + `user_prefs.json`（`save_pref(self._prefs_path, "allow_third_party_scripts", bool(enabled))`；注意它返回的是**是否写入成功**而非值；`_prefs_path is None` 的嵌入 / 测试模式只改 cfg 不写盘）+ `script_mgr.allow_third_party` + 立即 `load_all(ctx)` + `autostart.reset_after_reload(ctx)`。只改 cfg 不落盘 = 重启失效；只落盘不 reload = 当场无效果。
- **开启**前必须 `goto_page(..., add_back=False)` 风险确认页（主进程内 exec、无沙箱、完全信任，并列出当前被拦下的脚本名）；**关闭**直接生效，不弹确认（向安全侧倾倒）。

### C6 ⚠️ 禁用保留编号 / 配置——`allocator.rebuild` 必须把 disabled id 一起传
- 证据：`slime/script/id_allocator.py:262-298` —— `rebuild(active_ids)` 会把不在集合里的旧分配一律回收；若禁用即回收，重启用后设置项编号可能漂移 / 被他人占用。
- **约束**：`rebuild(loaded_ids + disabled_ids, slot_sizes)`，disabled id 不在 `slot_sizes` 时 `rebuild` 自动沿用 `old[sid].slot_size`；只有**删除**才真正回收。`_disabled.json` 原子写（tmp + `os.replace`），损坏备份 `.bak` 后重建（照 `config_store` 范式）。

### C7 ⚠️ 线程与定时器规则
- 菜单回调全在主线程；调用 `load_all / unload_script / load_script` 一律传 `ctx`；不得引入无 receiver 的 `QTimer.singleShot`（如需要沿用 `_hold_timer` 范式）。

---

## 2. 工作项（按 Phase）

### Phase 1 · P0 核心（脚本管理）

#### SM-1 「设置 → 脚本管理」入口与页面骨架（M）
- **位置**：`slime/ui/menu/builder.py:56-73`；`slime/script_host.py`（新增 `build_manage_menu`）；`slime/script/manager.py`（新增 `get_manage_items`）。
- **方案**：
  1. `build_settings_submenu` 在「开机自启动」之后追加 `("脚本管理", ("submenu", host.script_host.build_manage_menu(host)))`（C2 兜底）。
  2. `build_manage_menu(ctx)` 条目顺序：`— 运行权限（全局）` → 14012 开关行 →（有拦截时）`⚠ 已拦截 N 个第三方脚本：a、b（需开启允许第三方脚本）` → `— 脚本列表（点开管理）` → 每脚本一行 `▸ 名称（内置/第三方 · brain/tool）`（载荷 `("submenu", self.build_script_manage_items(ctx, sid))`）→ `— 刷新脚本列表` / `— 打开脚本目录`。
  3. `ScriptManager.get_manage_items()` 统一返回 loaded + disabled 两段（blocked 由页面用现成 `blocked_scripts` 拼），字段：`script_id / name / type / builtin / state ∈ loaded | broken | tripped | disabled / enabled / missing_deps / error / path / can_delete`。
- **验收**：单测断言设置子菜单含「脚本管理」且载荷为 `("submenu", ...)`、位于「开机自启动」之后；无 `script_host` 的假 host 不抛错；`get_manage_items` 覆盖 loaded / disabled / blocked / broken 四态。
- **量**：M

#### SM-2 全局开关「允许第三方脚本」（14012）（M）
- **位置**：`slime_ball.py`（新增 `_set_allow_third_party`）；`slime/script_host.py`（`toggle_allow_third_party` / `open_allow_confirm`）；`slime/script/manager.py`（`set_allow_third_party`）。
- **方案**：
  1. `SlimeBall._set_allow_third_party(enabled: bool) -> bool`：`save_pref(self._prefs_path, "allow_third_party_scripts", bool(enabled))`（`None` 跳过）→ 改 `cfg.allow_third_party_scripts` → `script_mgr.set_allow_third_party(enabled, ctx=self)`（改属性 + `load_all`）→ `autostart.reset_after_reload(self)` → `menu.replace_root(self._root_menu_items())`；`logger.warning` 记录切换。
  2. 开启：`open_allow_confirm` 用 `ctx.menu.goto_page("开启第三方脚本", items, add_back=False)`，条目：`第三方脚本将以完整权限在主进程内运行（无沙箱）` / `只开启来源可信的脚本` /（有则）`当前会被加载的第三方脚本：…` / `✓ 确认开启` / `✗ 取消`→`("back",)`。确认后 `replace_root` 因路径仍为「设置 / 脚本管理」自动回到管理页。
  3. 关闭：直接 `_set_allow_third_party(False)`，不弹确认。
  4. 开关行文案：`✓ 允许第三方脚本：开` / `○ 允许第三方脚本：关（仅内置脚本）`；`build_script_menu` 的拦截引导文案「（设置→允许第三方脚本）」改为「（设置→脚本管理）」。
- **验收**：单测 ① 默认关 ② 开启后 `cfg` / `script_mgr.allow_third_party` / `load_all` / `save_pref` 均被调用 ③ 关闭后第三方被卸载且进 `blocked_scripts` ④ 确认页「取消」不触发 `_set_allow_third_party` ⑤ tmp prefs 文件再 `load_prefs` 断言落盘；`path=None` 不写盘不抛。
- **量**：M

#### SM-3 单脚本 启用 / 禁用（持久化 `_disabled.json`）（L）
- **位置**：`slime/script/manager.py`（`disabled_ids`、`_load_disabled` / `_save_disabled`、`disable_script` / `enable_script`、`load_all` 改造）；`slime/script_host.py`（`build_script_manage_items` / `toggle_script_enabled`）。
- **方案**：
  1. `__init__` 读 `config_dir/_disabled.json`（`{"disabled": [sid, ...]}`）；损坏 → 备份 `.bak` 重建；写用 tmp + `os.replace`。
  2. `load_all`：候选目录先解析 meta；`script_id in disabled_ids` → 不 import、不登记 `scripts`、不进 blocked，记入 `self.disabled_scripts`（含 name / type / path / 内置标记），记 info 日志；`allocator.rebuild(loaded_ids + disabled_ids, slot_sizes)` 保留编号（C6）。
  3. `disable_script(sid, ctx) -> bool`：脚本须已加载；`unload_script(sid, reclaim_id=False, ctx=ctx)` → 加入 `disabled_ids` → 落盘 → 重建分配表保留该 id；返回 True。
  4. `enable_script(sid, ctx) -> bool`：从 `disabled_ids` 移除并落盘 → 从 `disabled_scripts` 取 path（缺失则重扫）→ `load_script(path, ctx)` → 成功则 `register_script_settings` + `allocator.rebuild` 校正；失败（第三方被全局拦 / 缺依赖 / 导入错）返回 False 并在页面显示 broken 原因。
  5. 每脚本子页 `build_script_manage_items(ctx, sid)`：标题 `脚本·<name>（内置/第三方·type）`（C3 静态）；条目：状态只读行（`状态：启用中 / 已禁用 / 异常：<error>`）、`○ 禁用脚本` 或 `✓ 启用脚本`（点击 `toggle_script_enabled`，`replace_root` 保持当前子页）、`🗑 删除脚本…`（仅 `can_delete`，进删除确认页）、描述只读行。
- **验收**：单测 ① 禁用后 `load_all` 不再 import 该脚本、`get_menu_items` 不含、`get_manage_items` 含 `state=disabled` ② 再启用能加载且 `base_id` 与禁用前一致 ③ 新 manager 同目录重启后仍禁用 ④ 损坏 `_disabled.json` 自愈 ⑤ 内置脚本也可禁用 ⑥ 全局关与单脚本禁用互不干扰。
- **量**：L

#### SM-4 删除脚本（L）
- **位置**：`slime/script/manager.py`（`delete_script`）；`slime/script_host.py`（`open_delete_confirm` / `do_delete`）；`slime/autostart/state.py` + `host.py`（`forget(sid)`）；`slime/script/config_store.py`（`drop(sid)`：删 `<config_dir>/<sid>.json` + 清缓存）。
- **方案**：
  1. `delete_script(sid, ctx) -> tuple[bool, str]`：守卫（C4）→ 若已加载先 `unload_script(sid, reclaim_id=True, ctx=ctx)` → `shutil.rmtree(path)`（`OSError` 返回 `(False, "删除失败：<原因>")`）→ 清 `_disabled.json`、`config_store.drop(sid)`、`autostart.forget(sid)`（`_autostart.json`）、`allocator.reclaim(sid)` → `load_all(ctx)` 校正编号并刷新。
  2. 确认页 `goto_page("删除脚本·<name>", [("⚠ 将永久删除脚本目录：<path>", None), ("同时清除其配置、设置编号、自启记录与禁用记录", None), ("不可恢复", None), ("✓ 确认删除", lambda: do_delete(...)), ("✗ 取消", ("back",))], add_back=False)`；失败 `replace_page` 结果页带原因与返回；成功 `replace_root`（确认页非常驻子页，栈自然回落「脚本管理」）。
- **验收**：单测 ① 删第三方成功：目录不存在、config json 不存在、allocator 无该 id、`_disabled.json` / `_autostart.json` 无记录 ② 删内置被拒 ③ 路径不在 script_dir 或 symlink 被拒且目录未被删 ④ `rmtree` 抛 `OSError` 返回 False 且记录保留 ⑤ 删除已禁用脚本成功。
- **量**：L

### Phase 2 · 测试 / 文档 / 门禁

#### QA-1 新测试（M）
- 新建 `test_script_manage.py`：SM-1~SM-4 的 manager 行为（禁用 / 启用 / 删除 / 守卫 / 持久化 / 四态）。
- `test_script_host.py` 扩充：管理页条目、确认页、开关与启停回调、子页标题稳定性、blocked 提示新文案。
- 设置入口：新增断言（或并入 `test_refract_switch.py` 设置断言块）。

#### QA-2 文档与版本（S）
- `slime-version.json` / `pyproject.toml` / `slime/__init__.py` 升 `0.2.3`（三处一致）；CHANGELOG 0.2.3 条目；SCRIPT_GUIDE 补「脚本管理」说明；`docs/ctx_contract.md` 重新生成（`python tools/ctx_contract.py --write docs/ctx_contract.md`）。

#### QA-3 全量门禁与发布（S）
- `ruff check` 0、`ruff format --check`、`mypy` 0、`python tools/ctx_contract.py --check`、`python test_architecture.py` 18/18、`pytest` 目标 ≥ 305 passed / 10 skipped、覆盖率 ≥ 78.09%；CI py3.10 / 3.11 / 3.12 全绿。
- 实施完成后：zip 归档飞书「Slimel项目/版本归档」+ 发布记录；GitHub `chagoo-ctrl/slimel` 推 main + Release `v0.2.3`。

---

## 3. 文件变更总表

| 文件 | 涉及项 |
|---|---|
| `slime/ui/menu/builder.py` | SM-1（settings 子菜单加「脚本管理」，getattr 兜底） |
| `slime/script_host.py` | SM-1/2/3/4（`build_manage_menu`、`build_script_manage_items`、开关 / 启停 / 删除回调与确认页） |
| `slime/script/manager.py` | SM-1~4（`get_manage_items`、`disabled_ids` 与 `_disabled.json`、`disable_script` / `enable_script` / `delete_script`、`set_allow_third_party`、`load_all` 改造） |
| `slime/script/config_store.py` | SM-4（`drop(sid)`） |
| `slime/autostart/state.py`、`slime/autostart/host.py` | SM-4（`forget(sid)`） |
| `slime_ball.py` | SM-2（`_set_allow_third_party`） |
| `slime/__init__.py` | QA-2（版本号 0.2.3） |
| `slime/script/SCRIPT_GUIDE.md` | 补「脚本管理」说明 |
| `CHANGELOG.md` / `slime-version.json` / `pyproject.toml` | QA-2 |
| `docs/ctx_contract.md` | 自动重新生成（新增 `_set_allow_third_party`） |
| `test_script_manage.py`（新）/ `test_script_host.py` / `test_refract_switch.py` / `test_version_consistency.py` | QA-1 |
| `docs/PLAN_v0.2.3.md` | 本文件 |

---

## 4. 验收数字（必达）

| 关卡 | 0.2.2 基线 | 0.2.3 目标 |
|---|---|---|
| pytest | 287 passed / 10 skipped | **≥ 305 passed / 10 skipped** |
| 覆盖率 | 78.09% | **≥ 78.09%（不降）** |
| ruff / mypy | 0 / 0 | 0 / 0 |
| ctx 契约 / 架构 | 128 名 / 18·18 | 重新生成并通过 / 18·18 |
| 版本 | 0.2.2 | **0.2.3**（三处一致） |

---

## 5. 已定口径（原待拍板项按建议落定）

| 编号 | 问题 | 口径 |
|---|---|---|
| D1 | 内置脚本（emotion_cycle / particle_burst）能否删除 | **仅可禁用、不可删** |
| D2 | 「禁用」语义 | **不加载**（不 import、不进「脚本」菜单；保留配置 / 编号）；brain 的运行期停用仍走「脚本」页 |
| D3 | 删除时是否一并清脚本配置 / 编号 / 自启 / 禁用记录 | **全清**（确认页写明） |

---

## 6. 本轮明确不做

| 项 | 理由 |
|---|---|
| 脚本沙箱 / 权限隔离 / 子进程隔离 | 架构级工程，超出小版本；14012 仍默认关 |
| 脚本在线市场 / 一键安装包 | 无需求 |
| 修改 14012 默认值 | 保持默认关（0.2.2 信任边界，不回退） |
| 改动「脚本」菜单的既有行为 | 仅一条被拦提示引导文案改为指向「脚本管理」 |