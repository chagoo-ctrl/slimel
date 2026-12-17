"""更新器 CLI：由 updater/slimel_updater.py 和计划任务调用。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .engine import UpdateEngine, UpdateError
from .hosts import HelperHost
from .state import get_logger, read_json


def _default_root() -> Path:
    return Path(__file__).resolve().parents[2]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="slimel-updater", add_help=True)
    p.add_argument("--install-dir", default=os.environ.get("SLIME_INSTALL_DIR", ""))
    p.add_argument("--manifest-url", default=os.environ.get(
        "SLIME_MANIFEST_URL", "https://sagehuang.com/software/slime/update/manifest.json"))
    p.add_argument("--token", default=os.environ.get("SLIME_DL", ""))
    p.add_argument("--password", default=os.environ.get("SLIME_PASS", ""))
    p.add_argument("--check", action="store_true", help="只检查，不安装")
    p.add_argument("--install", action="store_true", help="检查并安装可用更新")
    p.add_argument("--status", action="store_true", help="打印本地更新状态")
    p.add_argument("--scheduled", action="store_true", help="计划任务模式：检查并按需安装")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.install_dir).expanduser() if args.install_dir else _default_root()
    logger = get_logger(root)
    host = HelperHost(root, logger=logger)
    engine = UpdateEngine(root, args.manifest_url, token=args.token,
                          password=args.password, host=host, logger=logger)

    if args.status:
        data = {
            "state": read_json(root / "update-state.json", {}),
            "result": read_json(root / "update-result.json", {}),
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    try:
        plan = engine.check()
    except UpdateError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": exc.code, "message": str(exc)},
                             ensure_ascii=False))
        else:
            print(f"检查失败：{exc.code} {exc}")
        return 2

    if args.check or not (args.install or args.scheduled):
        if args.json:
            print(json.dumps(plan.to_result(), ensure_ascii=False, indent=2))
        else:
            print(json.dumps(plan.to_result(), ensure_ascii=False, indent=2))
        return 0

    if plan.blocked:
        if args.json:
            print(json.dumps({"ok": False, "error": plan.blocked[0], "blocked": plan.blocked},
                             ensure_ascii=False))
        else:
            print("更新被阻塞：" + ",".join(plan.blocked))
        return 3
    if not plan.available:
        if args.json:
            print(json.dumps({"ok": True, "state": "up_to_date"}, ensure_ascii=False))
        else:
            print("已是最新版本")
        return 0

    try:
        result = engine.install(plan)
    except UpdateError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": exc.code, "message": str(exc)},
                             ensure_ascii=False))
        else:
            print(f"安装失败：{exc.code} {exc}")
        return 4
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("更新完成：" + json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
