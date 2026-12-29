"""单实例仲裁：Windows 命名互斥量 / POSIX flock + instance.json 探测。"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from pathlib import Path

from .instance_state import InstanceState, pid_alive, read_instance, remove_instance
from .ipc import ControlClient, ControlError

# Windows 互斥量残留 owner 已死后的重试参数：短间隔若干次，合计约 0.3s，
# 避免启动路径一次性 sleep 0.3s 卡住主线程。
_MUTEX_RETRY_ATTEMPTS = 5
_MUTEX_RETRY_INTERVAL = 0.06


@dataclass
class GuardResult:
    acquired: bool
    already_running: bool = False
    stale_removed: bool = False
    instance: InstanceState | None = None
    reason: str = ""


class SingleInstanceGuard:
    def __init__(self, root: str | Path, name: str = "Slimel", version: str = ""):
        self.root = Path(root)
        self.name = name
        self.version = version
        self._mutex = None
        self._lock_file = None
        self._acquired = False
        token = hashlib.sha256(str(self.root).encode("utf-8")).hexdigest()[:10]
        self.mutex_name = rf"Local\{name}-{token}"

    def acquire(self) -> GuardResult:
        if os.name == "nt":
            return self._acquire_windows()
        return self._acquire_posix()

    def _acquire_windows(self) -> GuardResult:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]  # 仅 Windows 提供 ctypes.windll
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

        def _create():
            # bInitialOwner=True：本线程成为互斥量 owner，release 时 ReleaseMutex 才合法。
            return kernel32.CreateMutexW(None, True, self.mutex_name)

        handle = _create()
        if not handle:
            return GuardResult(False, reason="CreateMutex failed")
        already = kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
        if already:
            inst = read_instance(self.root)
            if inst is not None and self._is_alive(inst):
                # 互斥量已存在且 owner 存活：该句柄不被本线程拥有，只关闭句柄，
                # 绝不调用 ReleaseMutex（释放未拥有的互斥量是错误语义）。
                kernel32.CloseHandle(handle)
                return GuardResult(False, already_running=True, instance=inst)
            # 句柄存在但 owner 已死：短间隔重试若干次，避免一次性卡主线程 0.3s。
            kernel32.CloseHandle(handle)
            handle = None
            for _ in range(_MUTEX_RETRY_ATTEMPTS):
                time.sleep(_MUTEX_RETRY_INTERVAL)
                cand = _create()
                if not cand:
                    continue
                if kernel32.GetLastError() != 183:
                    handle = cand
                    break
                kernel32.CloseHandle(cand)
            if not handle:
                inst = read_instance(self.root)
                return GuardResult(False, already_running=True, instance=inst)
        self._mutex = handle
        self._acquired = True
        if read_instance(self.root) is not None:
            remove_instance(self.root)
        return GuardResult(True)

    def _acquire_posix(self) -> GuardResult:
        import fcntl

        lock_path = self.root / ".slimel.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        f = open(lock_path, "a+")
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            f.close()
            inst = read_instance(self.root)
            return GuardResult(False, already_running=True, instance=inst)
        self._lock_file = f  # type: ignore[assignment]  # 遗留：None/float/int 兼容
        self._acquired = True
        if read_instance(self.root) is not None:
            remove_instance(self.root)
        return GuardResult(True)

    def _is_alive(self, inst: InstanceState) -> bool:
        if not pid_alive(inst.pid):
            return False
        if inst.control_address and inst.control_token:
            try:
                resp = ControlClient.request(inst.control_address, {"action": "ping"}, inst.control_token, timeout=1.5)
                return bool(resp.get("ok"))
            except ControlError:
                return False
        return True

    def write_state(self, state: InstanceState) -> None:
        from .instance_state import write_instance

        write_instance(self.root, state)

    def release(self) -> None:
        if not self._acquired:
            return
        self._acquired = False
        remove_instance(self.root)
        if os.name == "nt":
            if self._mutex:
                import ctypes

                ctypes.windll.kernel32.ReleaseMutex(ctypes.c_void_p(self._mutex))  # type: ignore[attr-defined]  # 仅 Windows 提供 ctypes.windll
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._mutex))  # type: ignore[attr-defined]  # 仅 Windows 提供 ctypes.windll
                self._mutex = None
        else:
            if self._lock_file is not None:
                import fcntl

                try:
                    fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
                finally:
                    self._lock_file.close()
                    self._lock_file = None
