"""单实例 + 本地控制通道测试。"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTimer

from slime.runtime.control import ControlServer
from slime.runtime.instance_state import InstanceState
from slime.runtime.ipc import ControlClient
from slime.runtime.single_instance import SingleInstanceGuard


def main() -> int:
    failures = []

    def check(name, ok, detail=""):
        print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"：{detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    tmp = Path(tempfile.mkdtemp())
    guard = SingleInstanceGuard(tmp, name="Test", version="0.1.33")
    first = guard.acquire()
    check("第一个实例拿到锁", first.acquired is True, first)
    server = ControlServer("test-runtime", lambda req: {"ok": True, "action": req.get("action")})
    server.start()
    guard.write_state(InstanceState(pid=os.getpid(), version="0.1.33",
                                    control_address=server.address,
                                    control_token=server.token, install_dir=str(tmp)))

    second = SingleInstanceGuard(tmp, name="Test", version="0.1.33")
    result = second.acquire()
    check("第二个实例识别已运行", result.acquired is False and result.already_running is True, result)

    out = []
    def worker():
        try:
            out.append(ControlClient.request(server.address, {"action": "ping"},
                                             server.token, timeout=5.0))
        except Exception as exc:  # noqa: BLE001
            out.append(repr(exc))

    t = threading.Thread(target=worker)
    t.start()
    QTimer.singleShot(5000, app.quit)
    app.exec()
    t.join(2)
    check("控制通道 ping", bool(out and out[0].get("ok") is True), out)

    server.stop()
    guard.release()
    check("释放后无实例状态", not (tmp / "instance.json").exists())
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n===== 单实例/控制通道测试：%d 通过 / %d 失败 =====" % (4 - len(failures), len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
