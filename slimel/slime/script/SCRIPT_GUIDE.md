# Slimel 脚本开发指南

脚本系统让你以「目录包 + `pyproject.toml`」的形式扩展悬浮球：把脚本放入
`slime/script/scripts/`，主程序启动时自动加载，右键菜单「脚本」子菜单中即可调用。
主程序（总成）负责加载、编号、配置持久化、菜单生成与异常隔离，你只需专注脚本逻辑。

---

## 1. 两种脚本类型

| 类型 | `type` | 入口函数 | 调用时机 | 典型用途 |
|------|--------|----------|----------|----------|
| 一次性工具 | `"tool"` | `run(ctx)` | 菜单点击时执行一次，跑完即结束 | 迸发粒子、截图、清理文件 |
| 驻留控制器 | `"brain"` | `update(ctx, dt)` | 启用后每帧调用（60fps） | 表情循环、自主行为、状态监听 |

`brain` 与内置 `demo`/`wander` 控制器同构：**只写意图字段，不直接改几何**。

---

## 2. 目录结构

一个脚本 = `scripts/` 下的一个目录，至少包含 `pyproject.toml` 与 `__init__.py`：

```
slime/script/scripts/
  my_script/
    pyproject.toml     # 元数据 + 配置声明 + 依赖（必需）
    __init__.py        # 入口函数（必需）
    helper.py          # 可选：内部子模块
```

目录名建议与 `id` 一致。复杂脚本可在目录内自由组织多个模块，入口模块内可用
相对导入（`from .helper import xxx`）。

---

## 3. pyproject.toml 字段

### 3.1 `[tool.slimel.script]` 主段

| 字段 | 必需 | 默认 | 说明 |
|------|------|------|------|
| `id` | 是 | — | 全局唯一标识，仅允许字母/数字/`_`/`-`，同时是配置命名空间 |
| `name` | 否 | =id | 菜单显示名 |
| `description` | 否 | "" | 功能描述（悬停说明） |
| `type` | 否 | `"tool"` | `"tool"` 或 `"brain"` |
| `author` | 否 | "" | 作者 |
| `version` | 否 | "" | 脚本版本 |
| `requires_slimel` | 否 | "" | 兼容的主程序版本，如 `">=0.1.10"`，不匹配仅警告 |
| `entry` | 否 | `<id>:run` / `<id>:update` | 入口，格式 `"模块:函数"` |
| `slot_size` | 否 | 50 | 占用的设置编号槽位数（一般无需改） |

### 3.2 配置项 `[tool.slimel.script.settings.<key>]`

每个子表声明一个可配置项，加载时注册到独立的 `SCRIPT_SETTINGS` 列表并分配编号：

| 字段 | 说明 |
|------|------|
| `label` | 设置界面显示名（缺省用 key） |
| `vtype` | `float` / `int` / `bool` / `str` / `color` / `tuple` |
| `vmin` / `vmax` / `step` | 数值范围与步长（可选） |
| `default` | 出厂默认值（首次运行写入配置文件） |
| `editable` | 是否在设置界面暴露，默认 true |
| `desc` | 说明文字 |

### 3.3 权限声明 `[tool.slimel.script.permissions]`（知情式，非强制）

```toml
[tool.slimel.script.permissions]
filesystem = false   # 是否读写文件
network = false      # 是否访问网络
subprocess = false   # 是否启动外部进程
```

### 3.4 依赖 `[project].dependencies`

声明第三方库。主程序加载时检查是否已安装，**缺失只标记不可用并提示，不会崩溃、
不会自动安装**，请手动 `pip install`。

---

## 4. 入口函数与生命周期钩子

```python
# ---------- tool 型：必需 ----------
def run(ctx):
    """菜单点击时执行一次。"""

# ---------- brain 型：必需 ----------
def update(ctx, dt):
    """启用期间每帧调用，dt 为距上一帧的秒数。"""

# ---------- 可选生命周期钩子（两种类型都可实现）----------
def on_load(ctx):
    """脚本被加载时调用一次。"""

def on_enable(ctx):   # 仅 brain 有意义
    """被启用时调用（在第一帧 update 之前）。"""

def on_disable(ctx):  # 仅 brain 有意义
    """被停用/卸载时调用，用于清理状态。"""
```

所有钩子与入口都在主进程内执行，异常会被主程序捕获：
- `tool` 异常只记录日志，不影响主程序，下次仍可点击；
- `brain` 连续失败 5 次自动熔断停用，菜单标记「[异常]」，可手动重新启用。

---

## 5. 读写配置

脚本通过 `ctx.script_cfg.view(脚本id)` 获得绑定自身的配置视图：

```python
def update(ctx, dt):
    cfg = ctx.script_cfg.view("my_script")
    speed = float(cfg.get("speed", 1.0))   # 缺省值 1.0
    cfg.set("speed", 2.0)                  # 写入（限流落盘，自动持久化）
```

- 配置值按 **key** 持久化到 `slime/script/script_configs/<id>.json`；
- 用户在 JSON 中修改的值优先于 `pyproject.toml` 的 `default`；
- 脚本升级新增配置项时，缺失的键自动用 `default` 补全，已有用户值不覆盖。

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

---

## 7. 设置编号系统（了解即可）

- 脚本设置编号范围 **20000~40000**，每个脚本默认分配连续 50 个（槽位）；
- 脚本内第 i 个配置项编号 = `base_id + i`；
- 编号分配记录持久化在 `script_configs/_allocator.json`，同一脚本重装后编号稳定；
- 卸载脚本时编号段回收并与相邻空闲段合并，供新脚本复用；
- **配置值按 key 而非编号存储**，因此编号回收/重分配不会导致配置值错乱；
- 卸载脚本默认保留其配置 JSON（便于重装恢复）。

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
entry = "my_script:update"    # tool 型默认 my_script:run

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
- 脚本加载失败（元数据错误 / 缺依赖 / 入口缺失 / 导入异常）会在菜单标记
  「[异常]」，详细堆栈见日志；
- 「— 打开脚本目录」可直接打开 `scripts/` 文件夹。
