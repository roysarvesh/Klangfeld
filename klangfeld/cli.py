"""klangfeld-ctl — Cross-platform CLI controller for klangfeld-d."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from .config import ipc_endpoint, load_config
from .doctor import run_doctor
from .ipc import ipc_call


def _print_doctor(report: dict[str, Any]) -> None:
    icons = {"pass": "[PASS]", "warn": "[WARN]", "fail": "[FAIL]"}
    print(f"Klangfeld Readiness Doctor (overall: {report['overall'].upper()})")
    print("-" * 60)
    for c in report["checks"]:
        print(f"{icons.get(c['status'], '[?]')} {c['name']}: {c['detail']}")
        if c.get("fix"):
            print(f"       Fix: {c['fix']}")


async def _run_cli(args: argparse.Namespace) -> int:
    endpoint = ipc_endpoint()
    cmd = args.command

    if cmd == "doctor":
        try:
            report = await ipc_call(endpoint, "doctor")
        except Exception:
            report = run_doctor(load_config())
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            _print_doctor(report)
        return 1 if report["overall"] == "fail" else 0

    method_map = {
        "status": ("status", {}),
        "press": ("press", {}),
        "release": ("release", {}),
        "toggle": ("toggle", {}),
        "cancel": ("cancel", {}),
        "undo": ("undo", {}),
        "mics": ("mics", {}),
    }

    if cmd in method_map:
        m, p = method_map[cmd]
        print(json.dumps(await ipc_call(endpoint, m, p), indent=2))
        return 0

    if cmd == "history":
        print(json.dumps(await ipc_call(endpoint, "history.list", {"query": args.query, "limit": args.limit}), indent=2))
        return 0

    if cmd == "replay":
        params: dict[str, Any] = {"id": args.id}
        if args.mode:
            params["mode"] = args.mode
        print(json.dumps(await ipc_call(endpoint, "replay", params), indent=2))
        return 0

    if cmd == "set-key":
        print(json.dumps(await ipc_call(endpoint, "secrets.set", {args.provider: args.key}), indent=2))
        return 0

    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="klangfeld-ctl", description="Klangfeld cross-platform CLI controller")
    sub = parser.add_subparsers(dest="command", required=True)

    for simple in ("status", "press", "release", "toggle", "cancel", "undo", "mics"):
        sub.add_parser(simple)

    doc_p = sub.add_parser("doctor", help="Run cross-platform Readiness & Permission Doctor")
    doc_p.add_argument("--json", action="store_true", help="Output JSON")

    hist_p = sub.add_parser("history", help="List recent dictation history")
    hist_p.add_argument("--query", default="")
    hist_p.add_argument("--limit", type=int, default=20)

    rep_p = sub.add_parser("replay", help="Replay a history entry through a Style")
    rep_p.add_argument("id", type=int)
    rep_p.add_argument("--mode", default="")

    key_p = sub.add_parser("set-key", help="Store API key securely (0600)")
    key_p.add_argument("key")
    key_p.add_argument("--provider", default="groq_api_key")

    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run_cli(args))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
