"""AUD2-5 统一日志与崩溃记录回归测试。

覆盖：
- ``setup_logging`` 建文件、handler 类型与滚动参数（maxBytes / backupCount / encoding）；
- 重复调用幂等，handler 数量不叠加；
- 日志内容包含消息与 formatter 字段（级别 / 线程名 / logger 名）；
- ``sys.excepthook`` 与线程 ``threading.excepthook`` 落完整 traceback；
- ``enable_faulthandler`` 启用不抛异常、返回 bool。

夹具会快照并恢复根 logger handlers / 全局 hooks / 模块级状态，避免污染其它测试。
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
import threading

import pytest

from slime import logging_setup


@pytest.fixture
def isolated_logging(tmp_path):
    """快照并恢复日志相关全局状态，测试结束后清理本模块安装的 handler 与 hook。"""
    root = logging.getLogger()
    crash_logger = logging.getLogger("slimel.crash")

    saved_root_handlers = list(root.handlers)
    saved_root_level = root.level
    saved_crash_handlers = list(crash_logger.handlers)
    saved_crash_propagate = crash_logger.propagate

    saved_excepthook = sys.excepthook
    saved_threading_hook = threading.excepthook
    saved_unraisablehook = sys.unraisablehook

    saved_log_file = logging_setup._log_file
    saved_fault_handle = logging_setup._fault_handle
    saved_original_excepthook = logging_setup._original_excepthook
    saved_original_threading_hook = logging_setup._original_threading_hook
    saved_original_unraisablehook = logging_setup._original_unraisablehook

    yield tmp_path

    # 关闭并移除测试期间挂到根 logger / crash logger 的 handler
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    for handler in list(crash_logger.handlers):
        crash_logger.removeHandler(handler)
        handler.close()
    for handler in saved_root_handlers:
        root.addHandler(handler)
    for handler in saved_crash_handlers:
        crash_logger.addHandler(handler)
    root.setLevel(saved_root_level)
    crash_logger.propagate = saved_crash_propagate

    sys.excepthook = saved_excepthook
    threading.excepthook = saved_threading_hook
    sys.unraisablehook = saved_unraisablehook

    logging_setup._log_file = saved_log_file
    logging_setup._fault_handle = saved_fault_handle
    logging_setup._original_excepthook = saved_original_excepthook
    logging_setup._original_threading_hook = saved_original_threading_hook
    logging_setup._original_unraisablehook = saved_original_unraisablehook

    # 清理幂等标记与 faulthandler，避免影响后续测试
    if hasattr(sys, logging_setup._EXC_MARK):
        delattr(sys, logging_setup._EXC_MARK)
    try:
        import faulthandler

        faulthandler.disable()
    except Exception:
        pass


def _marked_handlers() -> list[logging.Handler]:
    root = logging.getLogger()
    return [h for h in root.handlers if getattr(h, logging_setup._HANDLER_MARK, False)]


def test_setup_creates_log_file_and_handler_params(isolated_logging):
    log_path = logging_setup.setup_logging(isolated_logging)

    assert log_path == isolated_logging / "logs" / "slimel.log"
    handlers = _marked_handlers()
    assert len(handlers) == 1

    handler = handlers[0]
    assert isinstance(handler, logging.handlers.RotatingFileHandler)
    assert handler.maxBytes == 5 * 1024 * 1024
    assert handler.backupCount == 3
    assert handler.encoding == "utf-8"


def test_setup_logging_is_idempotent(isolated_logging):
    logging_setup.setup_logging(isolated_logging)
    logging_setup.setup_logging(isolated_logging)

    assert len(_marked_handlers()) == 1


def test_log_record_contains_message_and_formatter_fields(isolated_logging):
    log_path = logging_setup.setup_logging(isolated_logging)

    logging.getLogger("slimel.test_probe").info("hello-slime-probe-42")

    text = log_path.read_text(encoding="utf-8")
    assert "hello-slime-probe-42" in text
    assert "INFO" in text
    assert "MainThread" in text
    assert "slimel.test_probe" in text


@pytest.mark.qt_no_exception_capture
def test_excepthook_writes_full_traceback(isolated_logging):
    log_path = logging_setup.setup_logging(isolated_logging)
    logging_setup.install_excepthooks()

    try:
        raise ValueError("boom-exc-2026")
    except ValueError:
        exc_type, exc_value, tb = sys.exc_info()
        sys.excepthook(exc_type, exc_value, tb)

    text = log_path.read_text(encoding="utf-8")
    assert "Traceback" in text
    assert "ValueError" in text
    assert "boom-exc-2026" in text


@pytest.mark.qt_no_exception_capture
@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_threading_excepthook_writes_traceback(isolated_logging):
    log_path = logging_setup.setup_logging(isolated_logging)
    logging_setup.install_excepthooks()

    def worker() -> None:
        raise RuntimeError("thread-boom-77")

    thread = threading.Thread(target=worker, name="probe-worker")
    thread.start()
    thread.join(timeout=5)
    assert not thread.is_alive(), "测试线程应在超时前结束"

    text = log_path.read_text(encoding="utf-8")
    assert "Traceback" in text
    assert "RuntimeError" in text
    assert "thread-boom-77" in text
    assert "probe-worker" in text


def test_enable_faulthandler_returns_bool(isolated_logging):
    fault_path = isolated_logging / "logs" / "faulthandler.log"

    result = logging_setup.enable_faulthandler(fault_path)

    assert isinstance(result, bool)
    assert result is True
    assert logging_setup._fault_handle is not None
