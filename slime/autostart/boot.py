"""Slime 本体的系统级开机启动注册（Windows 登录项，零 Qt）。

与 :mod:`slime.autostart.host` 的分工
------------------------------------
* 本模块：登记**主程序自己**——用户登录 Windows 后由 Explorer 拉起
  ``pythonw.exe slime_ball.py``；
* ``host.py``：主程序已经跑起来之后，按脚本声明延迟拉起脚本服务。

为什么用 ``HKCU\\...\\Run`` 而不是启动文件夹 / 计划任务
-----------------------------------------------------
* 不需要管理员权限，不弹 UAC，只影响当前用户；
* 不产生额外 .lnk/.bat 文件，卸载 = 删一个注册表值；
* 启动文件夹的 .lnk 要 COM(IShellLink)，.bat 会闪控制台黑框；
* 计划任务更适合需要提权 / 延迟 / 失败重启的场景，桌面宠物不需要，
  且部分企业策略会禁用任务计划。

已知边界
--------
* 这是「用户登录后启动」，不是「Windows 内核启动即运行」：GUI 程序必须活在
  用户会话里，真正的开机服务跑在 Session 0，看不到桌面，不适用。
* 用户在「任务管理器 → 启动应用」里禁用后，Run 值仍然存在，本模块只读注册表
  会继续显示 ✓；该状态在 ``Explorer\\StartupApproved\\Run`` 里，v0.1.32 不解析。
"""
from __future__ import annotations

import importlib.util
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, List, Optional

logger = logging.getLogger(__name__)

#: 注册表位置与值名（值名固定，便于卸载/排查，不随版本变化）
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Slimel"

#: 开机启动状态（菜单按这些值决定文案与点击行为）
STATUS_UNSUPPORTED = "unsupported"
STATUS_DISABLED = "disabled"
STATUS_ENABLED = "enabled"
STATUS_STALE = "stale"      # 有登记，但指向别的解释器/脚本（项目被移动、换 venv）
STATUS_ERROR = "error"      # 注册表读/写失败（权限、策略等），详见 last_error


def build_launch_command() -> List[str]:
    """返回写入 Run 键的命令行参数表（不含引号，交给 ``list2cmdline``）。

    三种运行形态：

    * PyInstaller 等冻结包：直接指向 exe；
    * 源码 / pip 安装：优先 ``pythonw.exe``（无控制台黑框）+ ``slime_ball.py``
      的绝对路径。按脚本路径启动时 Python 会把脚本目录放进 ``sys.path[0]``，
      因此不依赖注册表启动时的当前工作目录（Explorer 给的是 System32）；
    * 找不到 ``slime_ball`` 时抛 ``RuntimeError``，由调用方转成 STATUS_ERROR。
    """
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).resolve())]

    interpreter = Path(sys.executable)
    windowed = interpreter.with_name("pythonw.exe")
    if windowed.is_file():
        interpreter = windowed

    spec = importlib.util.find_spec("slime_ball")
    origin = getattr(spec, "origin", None) if spec is not None else None
    if not origin:
        raise RuntimeError("找不到 slime_ball 模块入口，无法登记开机启动")
    return [str(interpreter.resolve()), str(Path(origin).resolve())]


def _load_winreg() -> Optional[Any]:
    """仅在 Windows 导入 winreg；其它平台返回 None，菜单显示「不支持」。"""
    if sys.platform != "win32":
        return None
    try:
        import winreg
    except ImportError:  # 理论上不会发生，防御裁剪过的 Python
        return None
    return winreg


def _same_command(current: str, expected: str) -> bool:
    """Run 值是命令行字符串；大小写不敏感（Windows 路径语义）。"""
    return current.strip().casefold() == expected.strip().casefold()


class SystemBootManager:
    """主程序自身的开机启动注册表读写。

    ``registry`` / ``command_builder`` / ``platform`` 都可注入，测试用内存假
    注册表即可覆盖全部分支，不需要 Windows 机器。
    """

    def __init__(self, *, registry: Any = None,
                 command_builder: Optional[Callable[[], List[str]]] = None,
                 platform: Optional[str] = None) -> None:
        self._registry: Optional[Any] = (
            registry if registry is not None else _load_winreg())
        self._platform: str = platform if platform is not None else sys.platform
        self._command_builder: Callable[[], List[str]] = (
            command_builder or build_launch_command)
        #: 最近一次失败的中文原因（成功时清空），供菜单/日志展示
        self.last_error: str = ""

    # ------------------------------------------------------------------
    # 状态
    # ------------------------------------------------------------------
    @property
    def supported(self) -> bool:
        """当前平台 + 运行环境是否支持注册（Linux/macOS 为 False）。"""
        return self._platform == "win32" and self._registry is not None

    def command_line(self) -> str:
        """当前进程应登记的命令行（Windows 规则加引号）。"""
        parts = [str(part) for part in self._command_builder()]
        if not parts:
            raise RuntimeError("开机启动命令为空")
        return subprocess.list2cmdline(parts)

    def status(self) -> str:
        """返回 STATUS_*；读失败不会抛异常，只记 ``last_error``。"""
        if not self.supported:
            return STATUS_UNSUPPORTED
        try:
            current = self._read_raw()
        except OSError as exc:
            self.last_error = f"读取注册表失败：{exc}"
            logger.warning("[boot] %s", self.last_error)
            return STATUS_ERROR

        if current is None:
            return STATUS_DISABLED
        if not current:  # 空串 / 非 REG_SZ：按脏数据对待，点一下即可修复
            return STATUS_STALE

        try:
            expected = self.command_line()
        except Exception as exc:  # noqa: BLE001 - 入口定位失败要转成菜单状态
            self.last_error = f"生成启动命令失败：{exc}"
            logger.error("[boot] %s", self.last_error)
            return STATUS_ERROR

        return STATUS_ENABLED if _same_command(current, expected) else STATUS_STALE

    # ------------------------------------------------------------------
    # 写
    # ------------------------------------------------------------------
    def enable(self) -> bool:
        """写入/覆盖 Run 值；成功返回 True，失败把原因放进 ``last_error``。"""
        if not self.supported:
            self.last_error = "当前系统不支持开机启动"
            return False
        try:
            command = self.command_line()
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"生成启动命令失败：{exc}"
            logger.error("[boot] %s", self.last_error)
            return False

        reg = self._registry
        try:
            key = reg.CreateKeyEx(
                reg.HKEY_CURRENT_USER, RUN_KEY, 0, self._flags(reg.KEY_SET_VALUE))
            try:
                reg.SetValueEx(key, VALUE_NAME, 0, reg.REG_SZ, command)
            finally:
                reg.CloseKey(key)
        except OSError as exc:
            self.last_error = f"写入注册表失败：{exc}"
            logger.error("[boot] %s", self.last_error)
            return False

        self.last_error = ""
        logger.info("[boot] 已登记开机启动：%s", command)
        return True

    def disable(self) -> bool:
        """删除 Run 值；本来就不存在也返回 True（幂等）。"""
        if not self.supported:
            self.last_error = "当前系统不支持开机启动"
            return False

        reg = self._registry
        try:
            try:
                key = reg.OpenKey(
                    reg.HKEY_CURRENT_USER, RUN_KEY, 0,
                    self._flags(reg.KEY_SET_VALUE))
            except FileNotFoundError:
                self.last_error = ""
                return True
            try:
                try:
                    reg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
            finally:
                reg.CloseKey(key)
        except OSError as exc:
            self.last_error = f"删除注册表值失败：{exc}"
            logger.error("[boot] %s", self.last_error)
            return False

        self.last_error = ""
        logger.info("[boot] 已取消开机启动")
        return True

    def toggle(self) -> str:
        """按当前状态切换：开→关；关/失效→写（失效即修复）。返回切换后的状态。"""
        before = self.status()
        if before == STATUS_ENABLED:
            self.disable()
        elif before in (STATUS_DISABLED, STATUS_STALE):
            self.enable()
        else:
            logger.warning("[boot] 状态 %s 不允许切换：%s",
                           before, self.last_error or "未知原因")
        return self.status()

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _flags(self, base: int) -> int:
        """强制 64 位注册表视图，避免 32 位 Python 写进 WOW64 重定向分支。"""
        return base | getattr(self._registry, "KEY_WOW64_64KEY", 0)

    def _read_raw(self) -> Optional[str]:
        """返回 Run 值；键/值不存在返回 None，类型不对返回空串。"""
        reg = self._registry
        try:
            key = reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0,
                              self._flags(reg.KEY_READ))
        except FileNotFoundError:
            # 整个 Run 键都不存在（极少见）：等价于没有登记
            return None
        try:
            try:
                value, vtype = reg.QueryValueEx(key, VALUE_NAME)
            except FileNotFoundError:
                return None
        finally:
            reg.CloseKey(key)
        if vtype != reg.REG_SZ or not isinstance(value, str):
            return ""
        return value.strip()
