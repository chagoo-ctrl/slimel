# Slimel — 像素风天蓝色发光水球悬浮球

PySide6 透明置顶桌面悬浮球：弹性膜交互、长按悬挂水滴、甩出撞边粘墙、松手下坠弹跳、右键本体变形菜单、Liquid Glass 折射与光标倒影。

## 快速开始

```bash
# 依赖：PySide6 + numpy + cryptography（PySide6 必须用官方源，清华源没有）
pip install PySide6 numpy cryptography -i https://pypi.org/simple/

# 在 slimel/ 目录下运行（包外代码用 from slime import ... 绝对包导入；
# slime/ 包内部互相引用一律用 from .xxx 相对导入）
cd slimel
python slime_ball.py
```

- Python ≥ 3.10
- numpy ≥ 1.16（`np.interp(period=...)` 需要）
- cryptography ≥ 41（更新包 AES-GCM 解密需要）
- Python 3.10 另需 `tomli`（3.11+ 用标准库 tomllib，依赖已自动声明）

## 开机启动

右键 → 设置 → 开机自启动 → 点「○ 开机启动 Slime」。写入当前用户的
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，**不需要管理员权限**，
只影响当前登录用户；再点一下即删除。

- 只支持 Windows；Linux/macOS 菜单显示「当前系统不支持开机启动」。
- 是「用户登录后启动」，不是内核开机即运行（GUI 必须在用户会话里）。
- 移动项目目录或换 Python 环境后，菜单会显示「路径已失效，点此修复」，
  点一下即按当前路径重写。
- 在「任务管理器 → 启动应用」里手动禁用后，注册表值仍存在，菜单仍显示 ✓。
- 少数安全软件会对「写入启动项」弹告警，这是正常的登录项注册，不是提权操作。

## 更新

设置 → 更新。首次使用需要输入分发库签发的下载令牌（`md5=...&expires=...`）和更新包解压密码；
两者只保存在本次进程内，不写配置文件、不放进命令行。更新器是独立 helper 进程：
先停 core，替换 `slime/` 与 `slime_ball.py`，保留 `slime/script/scripts` / `script_configs`，
再启动新 core；失败会自动回滚。自动检查默认开启，每天 03:00 后按抖动窗口检查一次。

## 交互

| 操作 | 效果 |
|------|------|
| 左键短按拖动 | 拖动球 |
| 长按 0.35s | 进入水滴悬挂（质心下垂+惯性晃动） |
| 悬挂时高速松手 | 甩出（FLY，撞边粘墙） |
| 悬挂时低速松手 | 下坠弹跳（FALL） |
| 粘墙后左键撕下 | 脱离墙壁（有撕下保护） |
| 右键 | 打开/关闭菜单（本体变形为圆角矩形面板） |

菜单「设置」包含「演示」（自动播放表情/触手/多边形序列）、「漫游」（自主飞行巡逻）、「开机自启动」（顶部开关让 Slime 本体随 Windows 登录启动；下方逐脚本勾选是否随主程序启动，另提供不落盘的「本次启动」与「停止」入口，脚本可追加自己的自启菜单项）、「文字效果」（循环切换 描边清晰/柔和阴影/原版无效果，默认深色描边保证任意背景上可读）与「菜单加粗」（字体加粗开关，点击后菜单保持展开）；「脚本」子菜单动态列出已安装的扩展脚本（`▷`工具 / `▤`带任务子页面的工具 / `○✓`控制器开关 / `[熔断]`点击重启用 / `[异常]`加载失败，名称后 `!` 表示声明了敏感权限），控制器开关与任务子页面动作点击后菜单保持展开；另有「退出」。

## 项目结构

```
slime_ball.py            主窗口 QWidget：窗口标志/鼠标事件/主循环编排
slime/
├── __init__.py          导出 SlimeConfig / SettingSpec / SETTINGS / 查询接口
├── config.py            SlimeConfig dataclass + SettingSpec 元数据注册表
├── physics.py           无 QWidget 依赖的数学/几何工具
├── boundary.py          ScreenBoundary：屏幕圆角矩形约束
├── particles.py         ParticleSystem：发射/更新/绘制
├── shapes/              身体轮廓构造包（geometry/deform/boolean/path + __init__ re-export）
├── lens.py              球面透镜扭曲（numpy 径向重映射）
├── frame_sources.py     帧来源协调：背景采集/光标抓取/帧缓存释放
├── interaction.py       膜交互：出入迟滞/凹陷顶出/wake/涟漪/粒子
├── eye.py               眼睛基准平滑/最终位置钳制/状态目标
├── renderer.py          SlimeRenderer：辉光/身体/折射/玻璃光/高光/倒影/涟漪/眼睛
├── capture.py           ScreenCapture：降频抓屏（affinity/opacity）
├── cursor_capture.py    Windows 系统光标图案抓取
├── gfx/                 通用绘制地基（路径原语/文字路径/笔刷/三件套/具名图元注册表）
├── ui/                  通用界面内核（Layer0）：config 联邦配置切片/style 样式级联/box 盒模型
│   └── menu/            菜单黑盒：ports/model/controller/icons/menu_paint/view（结构→状态机→绘制→视图）
├── autostart/           自启动（Layer2：boot 本体登录项 / state 脚本勾选 / menu 子页 / host 延迟调度）
├── menu.py              菜单门面：仅 re-export slime.ui.menu.view.SlimeMenu
├── menu_builder.py      主体「设置」子菜单构建 + 文字主题逻辑
├── form_view.py         FormView：球内表单/可编辑表格（与菜单实现同一面板协议）
├── panels/              面板子系统：PanelProtocol 协议 + FormController 表单控制器
├── states.py            状态常量 + 每状态 update 函数 + STATE_UPDATERS 分发表
├── demo.py              脚本化演示控制器
├── wander.py            自主漫游控制器（IDLE→FLY→STICK 循环 + 动效意图）
└── script/              脚本系统（模块化脚本总成）
    ├── manager.py       ScriptManager：扫描/加载/卸载/调用/熔断/菜单数据
    ├── config_store.py  每脚本一个 JSON 的配置读写与持久化
    ├── id_allocator.py  20000~40000 设置编号段的分配/弹性扩容/回收
    ├── registry.py      独立的 SCRIPT_SETTINGS 注册表与声明校验
    ├── message_hub.py   本地消息总线：外部程序 HTTP 推送 → 脚本 on_message
    ├── autostart_decl.py 自启动声明解析（引擎侧，零 Qt）
    ├── SCRIPT_GUIDE.md  脚本开发指南（规范/字段/接口/模板/自启动注册细则）
    └── scripts/         用户脚本目录（每个子目录是一个脚本包）
        ├── emotion_cycle/  内置示例：表情循环切换（brain 型）
        └── particle_burst/ 内置示例：粒子爆发（tool 型）
```

## 配置

所有可调参数集中在 `slime/config.py` 的 `SlimeConfig` dataclass，每项有唯一编号和 `SettingSpec` 元数据。运行时通过 `w.cfg.xxx` 访问；菜单/表单的界面参数为联邦切片 `w.cfg.ui.layout.*` / `w.cfg.ui.theme.*`（字段名即身份、无数字编号，定义在 `slime/ui/config.py`）。

```python
from slime import get_editable_settings, get_setting_by_id

get_editable_settings(w.cfg)  # 所有可自定义设置
get_setting_by_id(8009)  # 按编号查 SettingSpec
```

菜单里改过的标量设置（布尔/数值，以及 `capture_mode` 这类固定取值枚举）会写入**安装根目录**的
`user_prefs.json`，下次启动按「白名单 + 类型 + 范围」校验后回填，重启不再丢；出厂默认值仍只在
`SlimeConfig` 与 `SETTINGS` 里维护。文件损坏、超长、类型不符的项会被静默忽略；删除该文件即恢复
全部默认。更新器只替换 `slime/` 与 `slime_ball.py`，升级 core 不影响这份偏好。

## 扩展
- **脚本系统（推荐）**：在 `slime/script/scripts/` 放入「`pyproject.toml` + `__init__.py`」目录包即可被自动加载，右键「脚本」菜单调用。`tool` 型点击执行一次 `run(ctx)`（异常不熔断、可重复点击）；多任务 tool 可实现 `get_menu(ctx)`/`on_action(ctx,id)` 渲染独立任务子页面（长任务自动后台执行、运行中防重入）；`brain` 型启用后每帧执行 `update(ctx, dt)`（连续失败 5 次熔断，菜单点击即可重启用）；后台动作可用 `ctx.request_table(...)` 在史莱姆身体内展开可编辑表格（同步等待，str 只读/int/float 可编辑数值/text 可编辑文本，单击格输入、Tab 跳格、滚轮翻行、底栏左确认右取消，Enter 确认/Esc 取消，取消返回 None，设置里可回退系统弹窗），或用更简的 `ctx.request_input(title,[(key,label,kind,默认值)])` 做一行式输入（返回 dict/None）；脚本还可用 `[tool.slimel.script.receive]` 声明通道、实现 `on_message` 接收本地消息总线（`127.0.0.1:18923/msg/<脚本id>/<通道>`，供浏览器扩展等外部程序推送）。脚本配置项自动注册到独立的 `SCRIPT_SETTINGS`（编号 20000~40000，槽位随配置项数自动扩容）并按 key 持久化为 JSON；brain 开关与任务动作点击后菜单保持在当前页。**脚本缺第三方库时**：脚本菜单该项标为 `[缺依赖]`，点击可在史莱姆内确认后自动调用 pip 按 `pyproject.toml` 的 dependencies 安装（输出实时显示在只读菜单内、不弹命令行窗口，安装时身体边缘有顺时针忙碌波，右键可取消），装完自动重载。**脚本随主程序自启动**：在 `pyproject.toml` 写 `[tool.slimel.script.autostart]`（可只写 `enabled=true`，也可指定 `action/stop_action/delay`），主程序启动后按延迟在动作线程拉起；不想自启就不写，脚本完全不受影响；还可用 `on_autostart/on_autostart_stop` 自定义启停、用 `get_autostart_menu/on_autostart_action` 往自启页加自己的按钮。完整注册细则见 [slime/script/SCRIPT_GUIDE.md](slime/script/SCRIPT_GUIDE.md) 第 12 节。内置示例：`emotion_cycle`/`particle_burst`。业务型脚本独立分发，按 SCRIPT_GUIDE.md 放入 `scripts/` 即可加载。**信任边界**：脚本在主程序进程内直接执行、没有沙箱，默认只加载内置示例脚本；第三方脚本需在「设置 → 脚本」打开「允许第三方脚本」后才会被加载。

- **行为树/AI**：实现 `update(ctx, dt)` 方法，赋值 `w.brain = MyBrain()`。brain 只读状态+写意图字段（`expression`/`poly_sides`/`tentacles`/`desired_vx/vy` 等），不直接改几何。
- **新状态**：在 `states.py` 加常量+updater+注册，详见 `DEV.md §12.1`。
- **新表情**：在 `renderer.py` 加常量+`_draw_eye_*` 方法+分发分支。

## 开发者文档

完整架构、坐标系统、模块依赖、ctx 属性契约、状态机、渲染管线、配置规则等详见 [DEV.md](DEV.md)。

## 测试

```bash
cd slimel
bash run_tests.sh               # 一键回归（Win 用 run_tests.bat）：架构护栏 + 25 套单测 + 汇总
python test_architecture.py     # 主体架构护栏（纯静态 AST，无需 GUI）
python test_smoke.py             # 离屏冒烟测试
python test_script_system.py    # 脚本系统测试（编号/扩容/配置/加载/熔断）
python test_autostart.py        # 脚本自启动（声明解析/状态/启停/菜单/延迟调度）
python test_bootstart.py        # 本体开机启动（HKCU Run 状态机/修复/异常/菜单）
python test_update_manifest.py  # 更新清单/版本/白名单/撤销表
python test_update_engine.py    # 更新引擎端到端（假 HTTP + 临时安装根）
python test_update_encrypted.py # 加密包安装（SLIMEENC1 互通）
python test_refract_switch.py   # 透镜折射开关（8020/菜单门控）
python test_runtime_control.py  # 单实例 + 本地控制通道
python test_wander.py           # 漫游控制器 + 球内表单测试
QT_QPA_PLATFORM=offscreen pytest -v   # pytest 一次性收集（GUI 用例需 offscreen）
```

## 许可

本项目以 [MIT License](LICENSE) 开源，可自由使用、修改与分发（含商用）。
欢迎按 [CONTRIBUTING.md](CONTRIBUTING.md) 参与贡献。
