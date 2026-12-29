"""更新菜单的纯数据构建，方便单测；Qt 回调由 UpdateService 绑定。"""

from __future__ import annotations

from typing import Any


def build_update_menu(service: Any) -> list[tuple[str, object]]:
    items: list[tuple[str, object]] = [
        (f"当前版本：{service.local_version}", None),
        (f"打印服务：{service.lpf_version_text}", None),
        ("检查更新", service.check_now_ui),
    ]
    if service.available:
        items.append((f"立即安装：{service.available_text}", service.install_now))
    else:
        items.append((f"立即安装：{service.available_text}", None))
    items.extend(
        [
            (f"自动检查：{'开' if service.auto_enabled else '关'}", service.toggle_auto),
            (f"下次检查：{service.next_check_text}", None),
            (f"最近结果：{service.last_result_text}", None),
        ]
    )
    return items
