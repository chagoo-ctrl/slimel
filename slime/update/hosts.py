"""更新宿主：helper 通过控制通道操作 core；core 未运行时用进程方式兜底。"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Protocol

from ..runtime.instance_state import InstanceState, pid_alive, read_instance
from ..runtime.ipc import ControlClient, ControlError


class UpdateHost(Protocol):
    def status(self) -> dict[str, Any]: ...
    def stop_core(self, timeout: float = 20.0) -> bool: ...
    def start_core(self) -> bool: ...
    def wait_core_ready(self, timeout: float = 30.0) -> bool: ...
    def unload_script(self, script_id: str, timeout: float = 15.0) -> bool: ...
    def load_script(self, script_id: str, timeout: float = 30.0) -> bool: ...
    def reload_script(self, script_id: str, timeout: float = 30.0) -> bool: ...
    def log(self, event: str, **fields: Any) -> None: ...


class HelperHost:
    def __init__(self, root: str | Path, control_address: str = "", token: str = "", logger=None):
        self.root = Path(root)
        self.control_address = control_address
        self.token = token
        self.logger = logger

    def _state(self) -> InstanceState | None:
        return read_instance(self.root)

    def _endpoint(self) -> tuple[str, str]:
        if self.control_address and self.token:
            return self.control_address, self.token
        inst = self._state()
        if inst is not None:
            return inst.control_address, inst.control_token
        return "", ""

    def _request(self, action: str, **payload: Any) -> dict[str, Any]:
        address, token = self._endpoint()
        if not address or not token:
            raise ControlError("没有可用的控制通道")
        return ControlClient.request(address, {"action": action, **payload}, token, timeout=20.0)

    def status(self) -> dict[str, Any]:
        try:
            resp = self._request("status")
            if resp.get("ok"):
                data = resp.get("data") or {}
                data.setdefault("core_running", True)
                return data
        except ControlError:
            pass
        inst = self._state()
        if inst is not None and pid_alive(inst.pid):
            return {"core_running": True, "running": True, "version": inst.version}
        return {"core_running": False, "running": False, "print_busy": False, "active_jobs": 0}

    def stop_core(self, timeout: float = 20.0) -> bool:
        inst = self._state()
        if inst is None or not pid_alive(inst.pid):
            return True
        try:
            self._request("stop")
        except ControlError:
            pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not pid_alive(inst.pid):
                return True
            time.sleep(0.25)
        # 控制通道不可用/不退出时，兜底终止；只在 helper 明确要替换 core 时使用。
        try:
            self._terminate(inst.pid)
        except OSError:
            return False
        deadline = time.time() + 5.0
        while time.time() < deadline:
            if not pid_alive(inst.pid):
                return True
            time.sleep(0.2)
        return False

    @staticmethod
    def _terminate(pid: int) -> None:
        if os.name == "nt":
            import ctypes

            PROCESS_TERMINATE = 0x0001
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]  # 仅 Windows 提供 ctypes.windll
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
            if not handle:
                raise OSError("OpenProcess failed")
            try:
                kernel32.TerminateProcess(handle, 1)
            finally:
                kernel32.CloseHandle(handle)
        else:
            os.kill(int(pid), 15)

    def start_core(self) -> bool:
        exe = Path(sys.executable)
        if os.name == "nt":
            pythonw = exe.with_name("pythonw.exe")
            if pythonw.exists():
                exe = pythonw
        cmd = [str(exe), str(self.root / "slime_ball.py")]
        kwargs: dict[str, Any] = {
            "cwd": str(self.root),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        try:
            subprocess.Popen(cmd, **kwargs)
            return True
        except OSError:
            return False

    def wait_core_ready(self, timeout: float = 30.0) -> bool:
        deadline = time.time() + timeout
        last_pid = 0
        while time.time() < deadline:
            inst = self._state()
            if inst is not None and inst.pid != last_pid and pid_alive(inst.pid):
                last_pid = inst.pid
                try:
                    resp = ControlClient.request(
                        inst.control_address, {"action": "ping"}, inst.control_token, timeout=1.5
                    )
                    if resp.get("ok"):
                        return True
                except ControlError:
                    pass
            time.sleep(0.5)
        return False

    def unload_script(self, script_id: str, timeout: float = 15.0) -> bool:
        try:
            return bool(self._request("unload_script", script_id=script_id).get("ok"))
        except ControlError:
            return False

    def load_script(self, script_id: str, timeout: float = 30.0) -> bool:
        try:
            return bool(self._request("load_script", script_id=script_id).get("ok"))
        except ControlError:
            return False

    def reload_script(self, script_id: str, timeout: float = 30.0) -> bool:
        return self.unload_script(script_id, timeout) and self.load_script(script_id, timeout)

    def log(self, event: str, **fields: Any) -> None:
        if self.logger is not None:
            self.logger.info("%s %s", event, fields)
