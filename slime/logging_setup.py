"""统一日志与崩溃记录（AUD2-5）。

启动入口在组合根 ``main()`` 中按顺序调用：

    setup_logging()          # 根 logger 装滚动文件 handler（logs/slimel.log）
    install_excepthooks()    # 捕获主线程 / 线程未处理异常，traceback 落同一文件
    enable_faulthandler()    # 可选：段错误等致命崩溃栈转储到 logs/faulthandler.log

约束：

- 只依赖标准库，可作为 Layer0 叶子被任意层复用；
- 不改动 ``slimel.update`` logger（它 ``propagate=False``、自带 handler，不受影响）；
- 重复调用幂等：handler / hook 靠标记属性识别，不会叠加；
- 打包后 ``sys.stderr`` 可能为 ``None``，本模块只写文件、不依赖 stderr。
"""

from __future__ import annotations

import io
import logging
import logging.handlers
import os
import sys
import threading
from pathlib import Path
from types import TracebackType
from typing import Any, Callable, cast

# 项目根目录（slime/ 的上一级）：slime/logging_setup.py -> slime/ -> 项目根
_DEFAULT_ROOT: Path = Path(__file__).resolve().parent.parent

# 标记本模块安装的 handler / hook，用于幂等识别（挂在 handler / sys 对象上）
_HANDLER_MARK: str = "_slimel_file_handler"
_EXC_MARK: str = "_slimel_excepthooks_installed"

# 日志格式：时间 / 级别 / 线程名 / logger 名 / 消息
_FORMATTER: logging.Formatter = logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s")

# 当前主日志文件路径，供 excepthook / faulthandler 默认落点复用
_log_file: Path | None = None

# faulthandler 输出句柄必须模块级保活，避免被 GC 回收后句柄失效
_fault_handle: io.TextIOWrapper | None = None

# 安装 hook 前保存的原始 hook 引用，链式调用时直接调原 hook，避免递归包裹
_original_excepthook: Callable[[type[BaseException], BaseException, TracebackType | None], None] | None = None
_original_threading_hook: Callable[[threading.ExceptHookArgs], None] | None = None
_original_unraisablehook: Callable[[sys.UnraisableHookArgs], None] | None = None


def _resolve_log_path(root: str | os.PathLike[str] | None) -> Path:
    """解析主日志文件路径 ``<root>/logs/slimel.log``，并自动创建 logs 目录。"""
    root_path = Path(root) if root is not None else _DEFAULT_ROOT
    log_dir = root_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / "slimel.log"


def _exc_info(
    exc_type: type[BaseException] | None,
    exc_value: BaseException | None,
    exc_traceback: TracebackType | None,
) -> Any:
    """组装 ``Logger.error`` 的 exc_info 参数（允许 None 字段，绕过 typeshed 严格联合类型）。"""
    return (exc_type, exc_value, exc_traceback)


def setup_logging(
    root: str | os.PathLike[str] | None = None,
    *,
    level: int = logging.INFO,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
) -> Path:
    """给根 logger 安装滚动文件 handler（幂等）。

    Args:
        root: 项目根目录；默认取 ``slime/`` 的上一级。日志写入 ``<root>/logs/slimel.log``。
        level: 根 logger 级别，默认 ``logging.INFO``，避免把第三方库 DEBUG 噪音全开。
        max_bytes: 单个日志文件最大字节数，默认 5MB。
        backup_count: 滚动保留的旧日志份数，默认 3。

    Returns:
        主日志文件 ``Path``。
    """
    global _log_file
    log_path = _resolve_log_path(root)
    _log_file = log_path

    root_logger = logging.getLogger()
    existing = next(
        (h for h in root_logger.handlers if getattr(h, _HANDLER_MARK, False)),
        None,
    )

    if existing is not None:
        # 复用已安装 handler：更新滚动参数与格式；路径变更时卸下旧 handler 重建
        if isinstance(existing, logging.handlers.RotatingFileHandler):
            existing.maxBytes = max_bytes
            existing.backupCount = backup_count
            if Path(existing.baseFilename).resolve() != log_path.resolve():
                root_logger.removeHandler(existing)
                existing.close()
                existing = None
        else:
            root_logger.removeHandler(existing)
            existing = None

    if existing is None:
        handler = logging.handlers.RotatingFileHandler(
            str(log_path),
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        handler.setFormatter(_FORMATTER)
        setattr(handler, _HANDLER_MARK, True)
        root_logger.addHandler(handler)

    root_logger.setLevel(level)
    return log_path


def install_excepthooks(log_path: str | os.PathLike[str] | None = None) -> None:
    """安装主线程 / 线程 / 不可恢复异常钩子（幂等），完整 traceback 写入日志文件。

    Args:
        log_path: 兜底日志文件；默认复用 ``setup_logging`` 的主日志路径。
            仅当未先调用 ``setup_logging`` 时才会直挂兜底文件 handler。
    """
    global _original_excepthook, _original_threading_hook, _original_unraisablehook

    if getattr(sys, _EXC_MARK, False):
        return

    target = Path(log_path) if log_path is not None else (_log_file or _DEFAULT_ROOT / "logs" / "slimel.log")
    crash_logger = logging.getLogger("slimel.crash")

    # 未先走 setup_logging 时，给 crash logger 挂一个兜底文件 handler，保证异常落盘
    root_logger = logging.getLogger()
    has_root_handler = any(getattr(h, _HANDLER_MARK, False) for h in root_logger.handlers)
    if not has_root_handler and not any(getattr(h, _HANDLER_MARK, False) for h in crash_logger.handlers):
        target.parent.mkdir(parents=True, exist_ok=True)
        fallback = logging.handlers.RotatingFileHandler(
            str(target),
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        fallback.setFormatter(_FORMATTER)
        setattr(fallback, _HANDLER_MARK, True)
        crash_logger.addHandler(fallback)
        crash_logger.propagate = False

    # 保存原始 hook，链式调用直接调原引用，不经过 sys 上当前 hook，避免递归
    _original_excepthook = sys.excepthook
    _original_threading_hook = cast(
        Callable[[threading.ExceptHookArgs], None],
        threading.excepthook,
    )
    _original_unraisablehook = sys.unraisablehook

    def _sys_excepthook(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_traceback: TracebackType | None,
    ) -> None:
        """主线程未捕获异常：记录完整 traceback 后链式调用原 hook。"""
        logging.getLogger("slimel.crash").error(
            "未捕获的主线程异常",
            exc_info=(exc_type, exc_value, exc_traceback),
        )
        if _original_excepthook is not None:
            _original_excepthook(exc_type, exc_value, exc_traceback)

    def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
        """线程未捕获异常：记录线程名与完整 traceback 后链式调用原 hook。"""
        # 不同 CPython 版本的 ExceptHookArgs 字段略有差异：优先 thread_name，
        # 缺失时回退到 thread.name。
        thread_name = getattr(args, "thread_name", None)
        if thread_name is None and args.thread is not None:
            thread_name = args.thread.name
        logging.getLogger("slimel.crash").error(
            "线程 %s 未捕获异常",
            thread_name,
            exc_info=_exc_info(args.exc_type, args.exc_value, args.exc_traceback),
        )
        if _original_threading_hook is not None:
            _original_threading_hook(args)

    def _unraisablehook(args: sys.UnraisableHookArgs) -> None:
        """不可恢复异常（如析构函数抛错）：记录对象与 traceback 后链式调用原 hook。"""
        logging.getLogger("slimel.crash").error(
            "不可恢复的异常对象: %r",
            args.object,
            exc_info=_exc_info(args.exc_type, args.exc_value, args.exc_traceback),
        )
        if _original_unraisablehook is not None:
            _original_unraisablehook(args)

    sys.excepthook = _sys_excepthook
    threading.excepthook = _thread_excepthook
    sys.unraisablehook = _unraisablehook
    setattr(sys, _EXC_MARK, True)


def enable_faulthandler(log_path: str | os.PathLike[str] | None = None) -> bool:
    """启用 ``faulthandler``，把致命崩溃（段错误等）的栈转储写入日志文件。

    Args:
        log_path: 转储文件；默认 ``<root>/logs/faulthandler.log``。

    Returns:
        启用成功返回 ``True``；任何失败都只记 debug 日志并返回 ``False``，不抛异常。
    """
    global _fault_handle
    try:
        import faulthandler

        path = Path(log_path) if log_path is not None else (_DEFAULT_ROOT / "logs" / "faulthandler.log")
        path.parent.mkdir(parents=True, exist_ok=True)
        if _fault_handle is None:
            _fault_handle = open(path, "a", encoding="utf-8")
        faulthandler.enable(file=_fault_handle, all_threads=True)
        return True
    except Exception:
        logging.getLogger("slimel.logging_setup").debug("faulthandler 启用失败", exc_info=True)
        return False
