"""脚本缺依赖时的 pip 自动安装器。

设计要点
--------
- **后台线程**：pip 是阻塞型子进程，放在独立 daemon 线程跑，绝不卡 GUI 主循环；
  通过 Qt 信号把输出逐行 / 结束事件排队回主线程（AutoConnection 跨线程即队列连接）。
- **不弹 cmd 黑窗**：Windows 下用 ``CREATE_NO_WINDOW`` 创建标志，输出全部被管道
  收走并显示在史莱姆菜单的只读「安装中」页。
- **进度条兼容**：pip 在真 TTY 用 ``\\r`` 刷新动态进度条，管道下默认降级为按包
  文本行；这里强制 ``--progress-bar on`` 并同时按 ``\\r``/``\\n`` 切分，尽量抓到
  实时进度，抓不到时仍有 Collecting/Downloading/Installing 阶段行。
- **可取消**：``cancel()`` 调 ``Popen.terminate()`` 终止 pip 进程。
- **编码健壮**：强制子进程 UTF-8（PYTHONIOENCODING/PYTHONUTF8），文本流
  errors="replace"，并剥离 ANSI 转义，避免 Windows GBK 控制台崩解码。
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading

from PySide6.QtCore import QObject, Signal

logger = logging.getLogger(__name__)

# ANSI 转义序列（颜色/光标控制）正则，pip 输出里若带则剥除
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def pip_requirement(dep) -> str:
    """把 pyproject 里的一条 dependency 转成 pip 能接受的需求串。

    支持本项目自定义的 ``"pip名:导入名"`` 语法（如 ``pycryptodome:Crypto``）：
    pip 只认 pip 名，故切掉 ``:导入名`` 后缀；版本约束（``requests>=2.0``）保留。
    """
    raw = str(dep).strip()
    if ":" in raw:
        raw = raw.split(":", 1)[0].strip()
    return raw


class PipInstaller(QObject):
    """单次 pip 安装任务。一个实例只跑一次，需要再次安装请新建实例。

    Signals
    -------
    line(str)        : 一行清洗后的 pip 输出（阶段/进度），主线程接收。
    finished(bool,str): (是否成功, 结果摘要)，无论成功/失败/取消都会发一次。
    """

    line = Signal(str)
    finished = Signal(bool, str)

    def __init__(self, requirements, index_url: str = "", parent=None):
        super().__init__(parent)
        # 去重并保序，过滤空串
        seen = set()
        reqs = []
        for dep in requirements:
            req = pip_requirement(dep)
            if req and req not in seen:
                seen.add(req)
                reqs.append(req)
        self._reqs = reqs
        self._index_url = (index_url or "").strip()
        self._proc: "subprocess.Popen | None" = None
        self._thread: "threading.Thread | None" = None
        self._cancelled = False

    # ---------- 查询 ----------
    @property
    def requirements(self):
        return list(self._reqs)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ---------- 控制 ----------
    def start(self):
        """在后台线程启动安装；无有效依赖时直接发 finished(False)。"""
        if not self._reqs:
            self.finished.emit(False, "没有可安装的依赖")
            return
        self._thread = threading.Thread(target=self._worker, name="slimel-pip", daemon=True)
        self._thread.start()

    def cancel(self):
        """请求取消：标记并终止 pip 子进程（worker 随后发 finished(False,已取消)）。"""
        self._cancelled = True
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                logger.debug("终止 pip 子进程失败", exc_info=True)

    # ---------- 后台实现 ----------
    def _build_command(self):
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",  # 不刷新版本提示
            "--progress-bar",
            "on",  # 管道下也尽量输出 \r 进度
            *self._reqs,
        ]
        if self._index_url:
            cmd += ["--index-url", self._index_url]
        return cmd

    def _worker(self):
        cmd = self._build_command()
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        popen_kwargs = dict(
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # 错误流并入输出流，保序
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            bufsize=1,
        )
        if sys.platform == "win32":
            # 关键：不弹 cmd 黑窗
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[call-overload]  # ctypes/Popen 动态缓冲
        except FileNotFoundError as exc:
            self.finished.emit(False, f"找不到可用的 Python/pip：{exc}")
            return
        except Exception as exc:  # 启动失败不应炸主程序
            self.finished.emit(False, f"启动 pip 失败：{type(exc).__name__}: {exc}")
            return

        # 逐字符读取，按 \r（进度条刷新）或 \n（换行）切出最新一行
        buf: list[str] = []
        last_emitted = ""
        stream = self._proc.stdout
        while True:
            ch = stream.read(1)
            if ch == "":
                break
            if ch in "\r\n":
                text = _ANSI_RE.sub("", "".join(buf)).strip()
                buf = []
                if text and text != last_emitted:
                    last_emitted = text
                    self.line.emit(text)
            else:
                buf.append(ch)
        tail = _ANSI_RE.sub("", "".join(buf)).strip()
        if tail and tail != last_emitted:
            self.line.emit(tail)

        rc = self._proc.wait()
        if self._cancelled:
            self.finished.emit(False, "已取消安装")
        elif rc == 0:
            self.finished.emit(True, "安装完成：" + " ".join(self._reqs))
        else:
            self.finished.emit(False, f"pip 退出码 {rc}（依赖可能未装全）")
