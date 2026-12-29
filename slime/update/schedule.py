"""更新日程：v1 只支持每日 M H * * *。"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .state import atomic_write_json, read_json

_CRON_DAILY = "M H * * *"


@dataclass
class Schedule:
    auto_enabled: bool = True
    check_cron: str = "0 3 * * *"
    window_start: str = "03:00"
    window_end: str = "05:00"
    last_check: str = ""
    next_check: str = ""
    jitter_seconds: int = 0
    defer_until: str = ""

    @classmethod
    def path(cls, root: str | Path) -> Path:
        return Path(root) / "update-schedule.json"

    @classmethod
    def load(cls, root: str | Path) -> "Schedule":
        data = read_json(cls.path(root), {}) or {}
        obj = cls()
        for name in (
            "auto_enabled",
            "check_cron",
            "window_start",
            "window_end",
            "last_check",
            "next_check",
            "jitter_seconds",
            "defer_until",
        ):
            if name in data:
                setattr(obj, name, data[name])
        if not obj.next_check:
            obj.next_check = obj.compute_next(datetime.now()).isoformat(timespec="seconds")
        return obj

    def save(self, root: str | Path) -> None:
        atomic_write_json(
            self.path(root),
            {
                "auto_enabled": self.auto_enabled,
                "check_cron": self.check_cron,
                "window_start": self.window_start,
                "window_end": self.window_end,
                "last_check": self.last_check,
                "next_check": self.next_check,
                "jitter_seconds": self.jitter_seconds,
                "defer_until": self.defer_until,
            },
        )

    def parse_cron(self) -> tuple[int, int]:
        parts = str(self.check_cron).split()
        if len(parts) != 5 or parts[2:] != ["*", "*", "*"]:
            raise ValueError("v1 只支持每日 M H * * *")
        minute, hour = int(parts[0]), int(parts[1])
        if not (0 <= minute < 60 and 0 <= hour < 24):
            raise ValueError("cron 时间越界")
        return minute, hour

    def compute_next(self, after: datetime) -> datetime:
        minute, hour = self.parse_cron()
        candidate = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= after:
            candidate += timedelta(days=1)
        if self.jitter_seconds:
            candidate += timedelta(seconds=max(0, min(900, int(self.jitter_seconds))))
        return candidate

    def mark_checked(self, root: str | Path, at: datetime | None = None) -> None:
        at = at or datetime.now()
        self.last_check = at.isoformat(timespec="seconds")
        if not self.jitter_seconds:
            self.jitter_seconds = random.randint(0, 300)
        self.next_check = self.compute_next(at).isoformat(timespec="seconds")
        self.save(root)

    def due(self, at: datetime | None = None) -> bool:
        at = at or datetime.now()
        if not self.auto_enabled:
            return False
        if self.defer_until:
            try:
                if at < datetime.fromisoformat(self.defer_until):
                    return False
            except ValueError:
                pass
        try:
            return at >= datetime.fromisoformat(self.next_check)
        except ValueError:
            self.next_check = self.compute_next(at).isoformat(timespec="seconds")
            return False

    def defer(self, root: str | Path, minutes: int = 30) -> None:
        self.defer_until = (datetime.now() + timedelta(minutes=minutes)).isoformat(timespec="seconds")
        self.save(root)
