# Slimel 脚本开发指南

> **信任边界（2026-12·v0.2.2 起）**：脚本在主程序进程内以 `exec_module` 直接导入执行，
> **没有沙箱**，`permissions` 只是知情声明与菜单上的「高权限」标记，不做运行时拦截。
> 因此主程序**默认只加载内置脚本**（`emotion_cycle` / `particle_burst`）；
> 第三方脚本需要用户在设置里打开「允许第三方脚本」才会被导入。
> 只安装、只启用你信任其作者的脚本。

**脚本管理（v0.2.3 起）**：右键菜单「设置 → 脚本管理」是用户管理脚本的统一入口——
① 全局开关「允许第三方脚本」（配置 14012，默认关）；② 逐脚本启用/禁用（内置脚本仅可
禁用，禁用后不加载、不进「脚本」菜单，重启保持）；③ 删除第三方脚本（二次确认，连同
配置/编号/自启勾选/禁用记录一并清除）。内置脚本不可删除。

脚本系统让你以「目录包 + `pyproject.toml`」的形式扩展悬浮球：把脚本放入
`slime/script/scripts/`，主程序启动时加载（第三方脚本需先开启「允许第三方脚本」），
右键菜单「脚本」子菜单中即可调用。
主程序（总成）负责加载、编号、配置持久化、菜单生成与异常隔离，你只需专注脚本逻辑。

---

## 1. 两种脚本类型

| 类型 | `type` | 入口函数 | 调用时机 | 典型用途 |
|------|--------|----------|----------|----------|
| 一次性工具 | `"tool"` | `run(ctx)` | 菜单点击时执行一次，跑完即结束 | 迸发粒子、截图、清理文件 |
| 驻留控制器 | `"brain"` | `update(ctx, dt)` | 启用后每帧调用（60fps） | 表情循环、自主行为、状态监听 |

`brain` 与内置 `demo`/`wander` 控制器同构：**只写意图字段，不直接改几何**。

> 多个 brain 可以同时启用。它们按菜单名字典序依次执行，**后执行的 brain 会
> 覆盖同名的意图字段**（如 `expression`），需要协同效果时请避免多个脚本写同一字段。

---

## 2. 目录结构

一个脚本 = `scripts/` 下的一个目录，至少包含 `pyproject.toml` 与 `__init__.py`：

```
slime/script/scripts/
  my_script/
    pyproject.toml     # 元数据 + 配置声明 + 依赖（必需）
    __init__.py        # 入口函数（必需）
    helper.py          # 可选：内部子模块
    subpkg/__init__.py # 可选：子包（打包支持两级目录深度）
```

目录名建议与 `id` 一致。复杂脚本可在目录内自由组织多个模块，入口模块内可用
相对导入（`from .helper import xxx`）。发布包会自动包含脚本目录下两级深度内的
全部 `.py` 文件与 `pyproject.toml`。

---

## 3. pyproject.toml 字段

### 3.1 `[tool.slimel.script]` 主段

| 字段 | 必需 | 默认 | 说明 |
|------|------|------|------|
| `id` | 是 | — | 全局唯一标识，仅允许字母/数字/`_`/`-`，同时是配置命名空间 |
| `name` | 否 | =id | 菜单显示名 |
| `description` | 否 | "" | 功能描述 |
| `type` | 否 | `"tool"` | `"tool"` 或 `"brain"` |
| `author` | 否 | "" | 作者 |
| `version` | 否 | "" | 脚本版本 |
| `requires_slimel` | 否 | "" | 兼容的主程序版本，如 `">=0.1.10"`，不匹配仅警告 |
| `entry` | 否 | `<id>:run` / `<id>:update` | 入口，格式 `"模块:函数"`，模块名相对脚本包根解析（见下） |
| `slot_size` | 否 | 50 | 预留的设置编号槽位数（一般无需填写，配置项超出时自动扩容） |

**entry 模块名解析规则**（冒号左侧）：

| 写法 | 入口位置 |
|------|----------|
| 省略 entry | tool→`__init__.py` 的 `run`；brain→`__init__.py` 的 `update` |
| `"my_script:run"` | `__init__.py` 中的 `run`（模块名等于 id 即指包本体） |
| `"helper:run"` | 脚本目录下 `helper.py` 中的 `run` |
| `"subpkg.mod:func"` | 子包模块 `subpkg/mod.py` 中的 `func` |

子模块不存在或导入失败时，脚本标记为加载失败（菜单显示「[异常]」），详细原因见日志。

### 3.2 配置项 `[tool.slimel.script.settings.<key>]`

每个子表声明一个可配置项，加载时注册到独立的 `SCRIPT_SETTINGS` 列表并分配编号：

| 字段 | 说明 |
|------|------|
| `label` | 设置显示名（缺省用 key） |
| `vtype` | **仅允许** `float` / `int` / `bool` / `str` / `color` / `tuple`，缺省 `float`；非法值该项被跳过并告警 |
| `vmin` / `vmax` / `step` | 数值范围与步长（可选） |
| `default` | 出厂默认值（首次运行写入配置文件） |
| `editable` | 是否暴露为可编辑项，默认 true |
| `desc` | 说明文字 |

配置项 key（`<key>`）必须是非空字符串且**不能包含 `.`**（点是 `script_id.key`
命名空间分隔符）。非法配置项不会占用编号，也不会影响其他合法项。

> 当前版本**没有图形化设置界面**，核心设置与脚本设置均通过编辑 JSON 调整
> （见第 5 节）；`label/vmin/vmax/step` 等字段为未来设置界面预留。

### 3.3 权限声明 `[tool.slimel.script.permissions]`（知情式，非强制）

```toml
[tool.slimel.script.permissions]
filesystem = false   # 是否读写文件
network = false      # 是否访问网络
subprocess = false   # 是否启动外部进程
```

权限声明是**知情式**的：主程序不做运行时沙箱拦截，但任一项声明为 true 时，
加载会输出告警日志，菜单条目后追加 `!` 标记，提醒用户确认脚本来源可信。

### 3.4 依赖 `[project].dependencies`

声明第三方库。主程序加载时检查是否已安装：缺失不会崩溃，该脚本在菜单里标为
`[缺依赖]`。用户点击后可在悬浮球内确认，主程序会用**运行主程序的同一个 Python**
执行 `pip install`，按这里声明的依赖一次性装好并自动重载脚本；pip 输出实时显示
在只读菜单内（不弹命令行窗口），安装中身体边缘有顺时针忙碌波，右键可取消。可在
设置「脚本/安装」关闭自动安装（`script_install_enabled=false`，此时仅提示）、或用
`pip_index_url` 指定镜像源；版本约束（如 `requests>=2.31`）会原样传给 pip。

当 pip 包名与代码里的顶层导入名不一致时，用 `"pip名:导入名"` 语法声明，例如
PyCryptodome 的 pip 名是 `pycryptodome`、导入名是 `Crypto`：

```toml
[project]
dependencies = ["requests", "openpyxl", "pycryptodome:Crypto"]
```

> 冒号后的导入名只用于"缺没缺"的检测；自动安装时只取冒号前的 pip 名（含版本
> 约束），即上例实际执行 `pip install requests openpyxl pycryptodome`。

### 3.5 外部消息接收通道 `[tool.slimel.script.receive]`（可选）

声明脚本要接收哪些命名通道的外部消息（配合第 11 节消息总线）：

```toml
[tool.slimel.script.receive]
channels = ["cookie"]     # 外部 POST /msg/<脚本id>/cookie 会路由到 on_message
```

### 3.6 随主程序自启动 `[tool.slimel.script.autostart]`（可选）

声明「Slimel 主程序启动后自动拉起本脚本」。**不写这张表 = 脚本完全不参与
自启动**，不会出现在设置菜单里，也不需要改任何代码——这是默认行为。
完整注册语义、菜单表现与线程约束见第 12 节。

```toml
[tool.slimel.script.autostart]
enabled = true          # 首次登记默认勾选；用户在菜单里的选择优先
action = "start"        # 可选：启动走 on_action(ctx, "start")
stop_action = "stop"    # 可选：退出/关闭自启时走 on_action(ctx, "stop")
delay = 2.0             # 可选：本脚本延迟秒数（0~60，超出钳位）；缺省跟随全局
```

| 字段 | 必需 | 默认 | 说明 |
|------|------|------|------|
| `enabled` | 否 | `false` | 首次登记时是否默认勾选；用户改过之后以用户选择为准 |
| `action` | 否 | `""` | 启动动作 id，需同时实现 `on_action`；省略则自动找 `on_autostart` / `run` |
| `stop_action` | 否 | `""` | 停止动作 id，需同时实现 `on_action`；省略则找 `on_autostart_stop` |
| `delay` | 否 | 跟随全局 | 本脚本启动延迟（秒，0~60，超出钳位到边界）；全局默认 2 秒（`autostart_delay_seconds`） |

> `enabled` 只是**首次登记**的默认值，不是每次启动都强制打开。用户取消勾选后
> 记录在 `slime/script/script_configs/_autostart.json`，脚本升级/重装都不覆盖。


---

## 4. 入口函数与生命周期钩子

```python
# ---------- tool 型：必需（或实现 get_menu+on_action 走任务子页，见第 10 节）----------
def run(ctx):
    """菜单点击时执行一次。"""


# ---------- brain 型：必需 ----------
def update(ctx, dt):
    """启用期间每帧调用，dt 为距上一帧的秒数。"""


# ---------- 可选生命周期钩子（两种类型都可实现）----------
def on_load(ctx):
    """脚本被加载时调用一次。"""


def on_enable(ctx):  # 仅 brain 有意义
    """被启用时调用（在第一帧 update 之前）。"""


def on_disable(ctx):  # 仅 brain 有意义
    """被停用/卸载时调用，用于清理状态。"""


# ---------- 可选：随主程序自启动（声明见 3.6，完整规则见第 12 节）----------
def on_autostart(ctx):
    """主程序启动后自动调用（动作线程）；不实现则回退 action/run。"""


def on_autostart_stop(ctx):
    """关闭自启勾选或主程序退出时调用（同步），用于停服务、释放端口。"""
```

所有钩子与入口都在主进程内执行，异常会被主程序隔离：

- **tool 型**执行异常只记录日志、不影响主程序，**不会被熔断**，下次菜单点击仍可再次执行；
- **brain 型**连续失败 5 次会自动**熔断停用**（运行期状态）：菜单显示
  「[熔断] 名称（点击重启用）」，**直接点击该菜单项即可清除熔断并重新启用**，
  无需刷新脚本列表；
- 与熔断不同，**加载期失败**（元数据错误 / 缺依赖 / 入口缺失 / 导入异常）标记
  「[异常]」，这类问题需要修正脚本后通过「— 刷新脚本列表」重新加载。

---

## 5. 读写配置

脚本通过 `ctx.script_cfg.view(脚本id)` 获得绑定自身的配置视图：

```python
def update(ctx, dt):
    cfg = ctx.script_cfg.view("my_script")
    speed = float(cfg.get("speed", 1.0))  # 缺省值 1.0
    cfg.set("speed", 2.0)  # 写入（限流落盘，自动持久化）
```

- 配置值按 **key** 持久化到 `slime/script/script_configs/<id>.json`，当前版本
  没有设置 GUI，用户可直接编辑该 JSON（改后刷新脚本列表生效）；
- 用户在 JSON 中修改的值优先于 `pyproject.toml` 的 `default`；
- 脚本升级新增配置项时，缺失的键自动用 `default` 补全，已有用户值不覆盖；
- 卸载脚本默认保留其配置 JSON（便于重装恢复）。

---

## 6. ctx（SlimeBall）常用接口

### 6.1 意图字段（brain 写入，渲染层读取）

| 字段 | 取值 | 作用 |
|------|------|------|
| `ctx.expression` | `'normal'` / `'squeeze'` / `'hollow'` | 眼睛表情 |
| `ctx.poly_sides` | 0 / 3 / 4 / 5 / 6 | 多边形边数（0=圆） |
| `ctx.poly_morph` | 0.0~1.0 | 多边形形变程度 |
| `ctx.tentacles` | list[dict] | 触手参数列表 |
| `ctx.extra_shapes` | list[dict] | 附加布尔并集形状 |

> 注意：`desired_vx/vy` 当前为预留字段，物理层尚未消费，不能用于驱动移动。

### 6.2 公开方法 / 属性

| 接口 | 说明 |
|------|------|
| `ctx.cx` / `ctx.cy` | 球心内部坐标 |
| `ctx.R` | 球半径（内部坐标） |
| `ctx.S` | 像素缩放系数（内部→屏幕乘以 S） |
| `ctx.cfg` | 核心 `SlimeConfig`（只读为宜） |
| `ctx.dt` / `ctx.dt_scale` | 帧间隔 / 帧率缩放 |
| `ctx.add_ripple(x, y)` | 在内部坐标处添加一圈涟漪 |
| `ctx.particles.emit(x, y, count, speed, spread=, base_angle=)` | 发射粒子 |
| `ctx.state` | 当前状态（idle/drag/hang/fly/stick/fall/menu） |
| `ctx.call_on_main(fn)` | 把无参回调 `fn` 投递到主线程执行；后台线程需要碰 UI 时一律走这个（见 6.3） |

---

## 6.3 线程模型与主线程投递（很重要）

| 钩子 / 入口 | 所在线程 | 能否直接碰 UI |
|-------------|----------|---------------|
| `on_action(ctx, action_id)` | 动作线程池（后台 daemon） | 否 |
| `on_autostart_action(ctx, id)` | 动作线程池（后台 daemon） | 否 |
| `on_autostart(ctx)` / 自启 action/entry | 动作线程池（后台 daemon） | 否 |
| `on_message(ctx, channel, payload)` | 本地消息总线 HTTP 工作线程 | 否（保持轻量、线程安全） |
| `run(ctx)` | 主线程（菜单点击时同步执行） | 是 |
| `update(ctx, dt)` / `on_load` / `on_enable` / `on_disable` | 主线程 | 是 |

- **后台线程禁止直接触碰菜单 / 表单 / 任何 Qt UI**：`ctx.menu.*`（翻页、替换页、
  忙碌态、开合等变更类方法）、`ctx.set_busy()` 等都是主线程专属入口。在动作
  worker 线程里直接调用它们会被线程守卫拦下，抛出 `ThreadAccessError`（异常
  消息里带被调入口名与改用 `ctx.call_on_main` 的提示），而不是变成跨线程碰 Qt
  的随机崩溃。
- **需要在主线程做事时**，把逻辑包成无参回调交给 `ctx.call_on_main(fn)`：
  主线程上调用会同步执行；后台线程调用会经 Qt 信号排队到主线程执行。`fn` 内部
  抛异常只记日志，不会崩掉宿主。

  ```python
  def on_action(ctx, action_id):
      # 后台线程：不能直接 ctx.menu.goto_page(...) / ctx.set_busy(True)
      def refresh():
          ctx.set_busy(False)
          ctx.menu.replace_root(...)  # 在主线程执行

      ctx.call_on_main(refresh)
  ```

- **后台线程允许的既有接缝**（不要改成 `call_on_main`）：
  - `ctx.request_table(title, columns, rows)` / `ctx.request_input(title, fields)`：
    信号排队到主线程弹表单，当前后台线程同步阻塞等待用户确认/取消（有超时排队机制）；
  - `ctx.request_script_menu_refresh()`：线程安全的信号接缝，请求主线程刷新任务菜单。
- 不要在后台线程自己 `new QWidget` / 构造 Qt 对象（Qt 禁止后台线程建界面）。

---

## 7. 设置编号系统（了解即可）

- 脚本设置编号范围 **20000~40000**，每个脚本默认预留连续 50 个槽位；
- 脚本内第 i 个**合法**配置项编号 = `base_id + i`（非法声明被跳过、不占编号）；
- **弹性扩容**：当配置项数量超过当前槽位时，编号段自动扩大——优先原地向高地址
  扩展（base_id 不变），后方空间不连续时整体搬迁（base_id 变化，设置项自动按新
  编号重建）；槽位只扩不缩，避免编号抖动；
- 编号分配记录持久化在 `script_configs/_allocator.json`，同一脚本重装后编号尽量稳定；
- 卸载脚本时编号段回收并与相邻空闲段合并，供新脚本复用；
- **配置值按 key 而非编号存储**，因此编号扩容/回收/重分配都不会导致配置值错乱；
- 只有在配置项数量确实超过 50、或需要人为预留更大段时，才需要显式写 `slot_size`。

---

## 8. 完整模板

`pyproject.toml`：

```toml
[tool.slimel.script]
id = "my_script"
name = "我的脚本"
description = "做什么"
type = "brain"                # tool / brain
author = "you"
version = "1.0.0"
requires_slimel = ">=0.1.10"
entry = "my_script:update"    # 也可指向子模块，如 "brain_core:update"

[tool.slimel.script.settings.speed]
label = "速度"
vtype = "float"
vmin = 0.1
vmax = 5.0
step = 0.1
default = 1.0

[tool.slimel.script.permissions]
filesystem = false
network = false
subprocess = false

[project]
name = "my_script"
version = "1.0.0"
dependencies = []
```

`__init__.py`：

```python
import logging

log = logging.getLogger("slimel.script.my_script")

_timer = 0.0


def on_enable(ctx):
    ctx.expression = "normal"


def on_disable(ctx):
    ctx.expression = "normal"


def update(ctx, dt):
    global _timer
    cfg = ctx.script_cfg.view("my_script")
    speed = float(cfg.get("speed", 1.0))
    _timer += dt * speed
    if _timer > 1.0:
        _timer = 0.0
        ctx.add_ripple(ctx.cx, ctx.cy)
```

---

## 9. 调试

- 脚本 logger 建议命名为 `slimel.script.<id>`，日志会带脚本标识；
- 修改脚本后，右键「脚本 → — 刷新脚本列表」即可重新加载，无需重启主程序；
- 菜单标记含义：`▷` 可执行的 tool，`▤` 带任务子页面的 tool（见第 10 节），
  `○/✓` 未启用/已启用的 brain，
  `[熔断]` 连续出错已停用（点击重启用），`[异常]` 加载期失败（需修正后刷新），
  名称后 `!` 表示声明了敏感权限；
- 点击 brain 开关、任务子页面里的动作（含熔断重启用）后菜单会保持在当前页面，方便连续操作；
  点击普通 tool 或刷新列表则关闭菜单；
- 「— 打开脚本目录」可直接打开 `scripts/` 文件夹。

---

## 10. 自定义任务菜单（tool 进阶：多任务子页面）

当一个脚本要提供**多个任务**（而不是点一下跑一个 `run`）时，实现
`get_menu(ctx)` 与 `on_action(ctx, action_id)` 两个函数即可。主程序会把该脚本
渲染成 `▤ 名称`，点击进入「选任务运行」子页面，子页面内容由你的 `get_menu` 动态决定。

```python
# __init__.py
import time


def get_menu(ctx):
    """返回任务项列表，每次打开/刷新菜单时调用，因此可动态反映状态。
    每项支持三种写法：
      {"id":"job", "label":"执行任务", "enabled": True}
      ("job", "执行任务")
      "job"
    """
    return [
        {"id": "job_a", "label": "任务A"},
        {"id": "job_b", "label": "任务B（维护用）", "enabled": False},  # enabled=False 置灰
        ("open", "打开目录"),
    ]


def on_action(ctx, action_id):
    """在后台 daemon 线程执行，写同步业务即可，不要自己开线程。
    不能直接碰菜单/表单/UI；需要主线程执行的逻辑用 ctx.call_on_main(fn)（见 6.3）。"""
    if action_id == "job_a":
        time.sleep(3)  # 长任务不会卡住界面
    elif action_id == "open":
        ...
```

关键约定：

- **无需 `run`**：tool 型只要实现了 `on_action` 就可以不写 `run`（brain 不受影响，仍需 `update`）；
- **后台执行 + 防重入**：动作由主程序统一丢到线程池；同一动作运行中，菜单项自动
  变成 `⏳ …（运行中）` 并置灰，重复点击被忽略；
- **动态刷新**：动作开始/结束主程序会自动刷新任务页；脚本在其他线程里想主动刷新时，
  调用 `ctx.request_script_menu_refresh()`（线程安全，会切回主线程重建菜单并停留在当前页）；
- **弹「可编辑表格确认框」**：后台动作需要用户核对/修改一批数据再继续时，调用
  `ctx.request_table(title, columns, rows)`，主程序在史莱姆身体内展开表单（默认，
  可在设置里关闭回退系统弹窗），当前后台线程**同步阻塞**直到用户确认/取消：

  ```python
  # columns: (字段key, 表头, 类型)
  #   str=只读文本；int/float=可编辑数值（确认时自动转型校验）；text=可编辑自由文本（支持中文）
  cols = [("name", "收件人", "str"), ("pieces", "件数", "int"), ("weight", "重量kg", "float")]
  rows = [{"name": "张三", "pieces": 2, "weight": 9.5}]
  edited = ctx.request_table("下单前核对", cols, rows)
  if edited is None:
      return  # 用户点了取消（或按 Esc/右键）：中止后续动作
  for r in edited:  # 点了确认：数值列已转成 int/float
      ...
  ```

  - 面板内：单击可编辑格即进入输入（真实输入框，支持中文输入法/复制粘贴），
    Tab/↑↓ 在可编辑格间跳转，滚轮翻行（超过 7 行时），底栏同一行左「✓确认」、
    右「✗取消」，快捷键 Enter=确认、Esc/右键=取消。
  - 非法数值会在面板内红字提示、定位到出错格并**保持打开**，改对后才能确认。
- **一行式输入 `ctx.request_input`**：只要用户填几个值（不必多行表格）时更省事，
  返回单个 dict（取消返回 None）：

  ```python
  # fields: (key, 标签, 类型[, 默认值])；类型同上
  data = ctx.request_input("录入快递", [("carrier", "快递公司", "text", "顺丰"), ("qty", "件数", "int", 1)])
  if data is None:
      return
  print(data["carrier"], data["qty"])  # 确认后：'顺丰'、1（int）
  ```

  该方法只能在动作/消息等后台线程按上述方式等待，脚本不要自行 `new QWidget`
  （Qt 禁止后台线程直接建界面）。`request_table` 需要主程序 `>=0.1.14`，
  球内表单与 `request_input` 需要主程序 `>=0.1.18`；
- 菜单回调默认保持在任务子页面（无需返回值）；嵌套子菜单可任意深度（菜单项仍可用
  `("submenu", [...])` 形式继续下钻）。

---

## 11. 接收外部消息（本地消息总线）

主程序内置一个**只监听 127.0.0.1** 的 HTTP 消息总线，让外部程序（浏览器扩展、
本地其他工具）能把数据推给指定脚本。典型用途：浏览器扩展采集登录 Cookie 回传。

**脚本侧两步：**

1. pyproject 声明通道（见 3.5）：`[tool.slimel.script.receive] channels=["cookie"]`；
2. 实现接收函数：

```python
def on_message(ctx, channel, payload):
    """在 HTTP 工作线程被调用，应保持轻量（落盘/入队），重活丢给动作线程。
    payload：请求体是 JSON 则为解析后的对象，否则是 UTF-8 文本。"""
    if channel == "cookie":
        ...  # 保存 payload
```

**外部发送侧：**

```
POST http://127.0.0.1:18923/msg/<脚本id>/<通道>
Header: X-Report-Token: <总线token>          # 与主程序消息总线 token 一致
Body:  任意 JSON 或文本
```

- 总线**懒启动**：第一个声明通道的脚本加载后才监听端口，全部卸载后自动关闭；
- 未注册脚本 / 未声明通道返回 404，token 错误返回 403，接收函数抛异常返回 500；
- 仅绑定回环地址，局域网/外网不可达；默认端口 `18923`；
- token **每安装随机生成**并持久化在
  `slime/script/script_configs/_hub_token.json`（不在代码中硬编码，也不进 git），
  外部程序 / 浏览器扩展需读取该文件取得 token；
- CORS 仅放行 `message_hub.py` 中 `ALLOWED_ORIGINS` 白名单内的 Origin，默认空，
  需要跨域时按实际扩展 / 站点来源自行配置。

---

## 12. 随主程序自启动（「开机自启动」注册细则）

> **先澄清命名**：这里的「开机自启动」指**随 Slimel 主程序启动**，不是注册到
> Windows 开机项、也不创建计划任务。Slimel 退出后服务随之结束（若脚本实现了
> 停止钩子，会先被调用）。主程序**自身**的系统级登录启动由 v0.1.32 合并版内置
> （`设置 → 开机自启动` 顶部开关，见 README「开机启动」）；脚本不需要、
> 也不应该自己写注册表。

### 12.1 三种作者姿势（按需选最轻的）

| 你想要的效果 | 需要写什么 |
|--------------|-----------|
| 只是让现有 `run` / 任务动作在主程序启动后跑一次 | 写 `[tool.slimel.script.autostart]` 且 `enabled = true`（其余可省） |
| 启动/停止要做专门逻辑（开端口、建服务、清理） | 加 `on_autostart(ctx)` / `on_autostart_stop(ctx)` |
| 想在自启页里加自己的按钮（状态、重启、自检…） | 再加 `get_autostart_menu(ctx)` / `on_autostart_action(ctx, id)` |

**不写 autostart 表 = 什么都不发生**：脚本照常出现在「脚本」菜单，不会被自启、
不会出现在「设置 → 开机自启动」，也不需要为了兼容写任何空函数。只写空表
`[tool.slimel.script.autostart]` 会被登记到自启页，但 `enabled` 默认为 `false`，
不会自动启动；必须显式写 `enabled = true`。

### 12.2 最简接入：只声明，不写代码

```toml
[tool.slimel.script.autostart]
enabled = true        # 首次登记默认勾选（用户之后可改）
```

适用于已经有 `run(ctx)` 的 tool 脚本：主程序启动后按全局延迟调用一次 `run`。
任务子页脚本（`get_menu`/`on_action`、没有 `run`）则要指定动作：

```toml
[tool.slimel.script.autostart]
enabled = true
action = "start"
stop_action = "stop"
```

### 12.3 启动入口解析顺序（从高到低）

主程序在加载脚本时探测能力，按下面顺序选**第一个可用**的入口：

| 优先级 | 脚本实现 | 声明要求 | 说明 |
|--------|----------|----------|------|
| 1 | `on_autostart(ctx)` | 无 | 专用钩子，语义完全由作者定义 |
| 2 | `on_action(ctx, action_id)` | `action = "..."` | 复用任务动作，适合已有「启动服务」动作的脚本 |
| 3 | `run(ctx)` | 无（tool 型） | 最简，等价于菜单点一次 |
| — | `update(ctx, dt)`（brain） | **不自动启用** | brain 的启用状态归脚本菜单；要启动期动作请实现 `on_autostart` |

停止入口：

| 优先级 | 脚本实现 | 声明要求 | 调用时机 |
|--------|----------|----------|----------|
| 1 | `on_autostart_stop(ctx)` | 无 | 用户取消勾选且服务由自启拉起；主程序退出时 |
| 2 | `on_action(ctx, action_id)` | `stop_action = "..."` | 同上 |
| — | 无 | — | 不停止，随主进程结束；菜单不显示「停止」行 |

> 入口缺失（例如声明了 autostart、既没有 `on_autostart` 也没有 `run`/`action`）
> 不会把脚本标成坏脚本，只在自启页显示 `[自启异常] 名称` 并写一条告警日志；
> 脚本在「脚本」菜单里仍可正常手动使用。

### 12.4 菜单长什么样 / 用户怎么操作

「设置 → 开机自启动」每个脚本固定两行（有自定义菜单时第三行）：

```
— 点脚本行切换开/关；勾选=随主程序启动
✓ 自动启动：局域网对等打印代理      ← 点一下切换 ○/✓，保持本页
▶ 本次启动：局域网对等打印代理      ← 只拉起当前进程，不写持久化
▤ 局域网对等打印代理 · 自启菜单    ← 仅当脚本提供 get_autostart_menu
— 刷新自启动列表
```

- `✓` / `○`：**下次主程序启动**是否自动拉起；点一下立即生效：
  - `○ → ✓`：持久化 true，并**立刻启动一次**（不用等下次重启）；
  - `✓ → ○`：持久化 false；若本次服务是自启拉起的，顺手调用停止入口。
- `▶ 本次启动`：这是给「平时不想自启、这次想用」的场景准备的**一次性入口**，
  不改变 `✓/○`，下次启动仍按原设置。它就是需求里说的「次启动端口」。
- `■ 停止`：本次已由自启拉起且脚本有停止入口时出现；只停服务，不改勾选。
  在「脚本」任务页手动执行同一个 `stop_action`，也会同步清掉自启的「已启动」标记。
- `⏳ 正在启动` / `⏳ 正在停止`：对应动作仍在动作线程池执行；完成后自动刷新。
- `[异常]` / `[自启异常]`：加载失败 / 声明了但没有可用启动入口；置灰不可点。
- 所有切换/启停回调返回 `True`，菜单停留在本页，方便连续操作。

### 12.5 状态存哪里 / 谁优先

- 勾选状态：`slime/script/script_configs/_autostart.json`，与脚本业务配置分离
  （脚本重载不会丢；卸载脚本保留记录，重装后恢复用户选择）。
- 优先级：**用户菜单选择 > `pyproject.toml` 的 `enabled` 默认值**。
- `enabled` 只在「这个脚本第一次出现在自启表」时作为默认值；用户点过之后，
  改脚本里的 `enabled` 不会覆盖用户选择。要让所有用户重新默认开启，改脚本 id
  或删掉对应记录（不推荐）。

### 12.6 线程模型与硬约束（很重要）

| 回调 | 所在线程 | 约束 |
|------|----------|------|
| `on_autostart(ctx)` | 动作线程池（daemon） | 可做阻塞 IO / 起服务；**禁止创建 QWidget**；长任务写同步代码即可 |
| `on_action(ctx, action)` | 动作线程池（daemon） | 同上 |
| `run(ctx)` | 动作线程池（daemon） | 同上 |
| `on_autostart_stop(ctx)` | 动作线程池（取消勾选时）/ **主线程**（退出、卸载/刷新脚本时） | 都必须尽快返回（建议 ≤2 秒），只做停监听/释放端口/落盘；卸载/刷新在主线程调用，慢回调会卡 UI |
| `get_autostart_menu(ctx)` | 主线程（每次开菜单） | 必须快、无副作用、不能启动服务；只读状态 |
| `on_autostart_action(ctx, id)` | 动作线程池（daemon） | 同 `on_action`，同一 id 运行中会置灰防重入 |

- 后台线程的 UI 约束与主线程投递方式统一见 **6.3 线程模型**：动作 worker 线程
  直接调 `ctx.menu.*` / `ctx.set_busy()` 等主线程专属入口会被线程守卫拦下，抛
  `ThreadAccessError`；需要主线程执行的逻辑一律 `ctx.call_on_main(fn)`。
- 启动是**每个脚本一个可取消的 `QTimer`**：互不阻塞、顺序不保证；窗口关闭或
  脚本重载会取消未到点的定时器，延迟窗口内取消勾选也不会再拉起。需要先后
  关系时给后启动的脚本更大的 `delay`。
- 默认全局延迟 2 秒（`autostart_delay_seconds`，0~60 可调），脚本可用 `delay`
  覆盖。延迟从主程序构造完成开始算，悬浮球首帧不会被拖慢。
- 退出时 `autostart_stop_on_exit = true`（默认）才调用停止入口；关闭后服务随
  进程结束。停止入口抛异常只记日志，不会阻止退出。
- 刷新脚本列表 / 卸载脚本时，主程序会**先调用一次停止入口**（声明了
  `on_autostart_stop` 或 `stop_action` 才生效），避免旧模块的监听继续占用端口；
  因此停止入口应可被重复调用（幂等）。停止可能在启动动作尚未结束时被调用，
  服务内部要用锁/状态机保证“后到的停止”不会因为 `running` 还是 `False` 就
  直接返回，否则会留下仍在监听的线程。
- 自启动作和任务动作共用 `running_actions` 防重入：同一个 action id 在两边
  不会并发执行；同一脚本的 start/stop 即使 action id 不同，也由引擎生命周期锁
  串行执行（启动未结束时停止会等待，任务页与自启一致）。

### 12.7 自定义自启菜单（可选，不写完全没问题）

如果脚本想在自启页里放自己的按钮，实现这一对：

```python
def get_autostart_menu(ctx):
    """主线程调用，必须快、只读。返回格式与 get_menu 相同：
    {"id","label","enabled"} / (id, label) / "id"。"""
    return [
        {
            "id": "status",
            "label": "服务状态：" + ("运行中" if _svc.running else "已停止"),
            "enabled": False,
        },  # enabled=False = 只读展示
        {"id": "restart", "label": "重启服务"},
    ]


def on_autostart_action(ctx, action_id):
    """动作线程执行；只处理本脚本 get_autostart_menu 里的 id。"""
    if action_id == "restart":
        _svc.stop()
        _svc.start()
        ctx.request_script_menu_refresh()  # 让状态文字立刻刷新
```

规则：

- 只实现 `get_autostart_menu` 没实现 `on_autostart_action`：条目全部置灰（只读），
  避免出现点了没反应的假按钮；
- 只实现 `on_autostart_action` 没有 `get_autostart_menu`：不会出现子菜单入口；
- 动作执行中同一 id 自动 `⏳ …（运行中）` 并防重入；
- 不要在 `get_autostart_menu` 里调用 `ctx.request_script_menu_refresh()`（会递归）；
- 自启页只显示**声明了 autostart 表**的脚本，没声明的脚本不会出现在这里。

### 12.8 脚本内程序化查询（可选）

`ctx.autostart` 是自启动宿主，脚本可用它查询/操作（一般不需要）：

```python
ctx.autostart.is_started("my_script")  # 本次是否由自启拉起
ctx.autostart.is_enabled(ctx, "my_script")  # 下次启动是否自动拉起
ctx.autostart.start_once(ctx, "my_script")  # 等价菜单「本次启动」
ctx.autostart.stop(ctx, "my_script")  # 等价菜单「停止」
```

不要用它启动别的脚本（会绕过用户的自启设置）；跨脚本协作请走消息总线（第 11 节）。

### 12.9 完整例子 A：复用任务动作（服务型脚本的常见做法）

```toml
[tool.slimel.script]
id = "my_service"
name = "示例后台服务"
type = "tool"

[tool.slimel.script.autostart]
enabled = true
action = "start"
stop_action = "stop"
delay = 2.0
```

脚本无需改启动逻辑——它本来就有：

```python
def get_menu(ctx):
    return [{"id": "start", "label": "▶ 启动服务"}, ...]


def on_action(ctx, action_id):
    if action_id == "start":
        fabric.start()
    elif action_id == "stop":
        fabric.stop()
```

### 12.10 完整例子 B：专用钩子 + 自定义菜单（无 run 的服务脚本）

```python
# __init__.py
_svc = None


def on_autostart(ctx):
    """主程序启动后自动拉起（动作线程）。"""
    global _svc
    _svc = MyService(ctx.script_cfg.view("my_service"))
    _svc.start()  # 阻塞式监听也安全：在动作线程


def on_autostart_stop(ctx):
    """取消勾选时在动作线程、退出时在主线程调用；必须快、幂等。"""
    if _svc is not None:
        _svc.stop(timeout=2.0)


def get_autostart_menu(ctx):
    running = bool(_svc and _svc.running)
    return [
        {"id": "status", "label": "状态：" + ("运行中" if running else "已停止"), "enabled": False},
        {"id": "restart", "label": "重启服务"},
    ]


def on_autostart_action(ctx, action_id):
    if action_id == "restart" and _svc is not None:
        _svc.stop(timeout=2.0)
        _svc.start()
        ctx.request_script_menu_refresh()
```

对应 pyproject：

```toml
[tool.slimel.script.autostart]
enabled = true
delay = 1.0
```

### 12.11 排查清单

| 现象 | 原因 / 处理 |
|------|-------------|
| 自启页没有我的脚本 | 没写 `[tool.slimel.script.autostart]`；或脚本加载失败（看「脚本」菜单 `[异常]` 与日志） |
| 显示 `[自启异常]` | 声明了但没有可用启动入口：补 `on_autostart` / `action`+`on_action` / `run` |
| 勾了 ✓ 但启动没反应 | 看日志 `[autostart]` 与脚本自己的 logger；确认 `delay` 已到、脚本未 broken |
| 启动后菜单没变「已启动」 | 启动是异步提交，标记在提交成功时置位；若入口运行中抛异常，日志有 `动作 <入口键> 执行异常`（action 入口的键就是 action id） |
| 退出时服务没停 | 没实现 `on_autostart_stop` / 没配 `stop_action`；或设置里 `autostart_stop_on_exit=false` |
| 刷新脚本列表后端口仍占用 | 脚本没声明停止入口，卸载时无法自动停止；刷新后不会自动重启它，旧服务可能保留。重启主程序，或给脚本补 `on_autostart_stop` / `stop_action` |
| 旧版 Slimel 不识别 | `autostart` 表需要 **>=0.1.30**；旧宿主会忽略该表，脚本仍可手动启动 |

### 12.12 兼容性

- `autostart` 表是**可选扩展**：旧宿主（<0.1.30）读取 pyproject 时忽略未知表，
  脚本照常加载、`get_menu`/`on_action` 照常工作，只是不会自动启动；
- 因此脚本不必为了兼容旧宿主提升 `requires_slimel`；若希望明确提示用户，
  可在 README 注明「自启动需要 Slimel 0.1.30+」。
