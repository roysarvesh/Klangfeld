"""klangfeld-ctl — Cross-platform CLI controller for klangfeld-d."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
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

    if cmd == "apps":
        m = "apps.refresh" if args.refresh else "apps.list"
        print(json.dumps(await ipc_call(endpoint, m, {}), indent=2))
        return 0

    if cmd == "permissions":
        if args.set_app and args.policy:
            res = await ipc_call(endpoint, "permissions.set", {"app_id": args.set_app, "policy": args.policy})
            print(json.dumps(res, indent=2))
        else:
            apps = await ipc_call(endpoint, "apps.list", {})
            print(json.dumps([{"id": a["id"], "name": a["name"], "policy": a["policy"]} for a in apps], indent=2))
        return 0

    if cmd == "actions":
        print(json.dumps(await ipc_call(endpoint, "permissions.log", {"limit": args.limit}), indent=2))
        return 0

    if cmd == "skills":
        res = await ipc_call(endpoint, "skills.refresh" if args.refresh else "skills.get", {})
        if args.raw:
            print(res.get("content", ""))
        else:
            print(json.dumps(res, indent=2))
        return 0

    if cmd == "themes":
        if args.catalog:
            print(json.dumps(await ipc_call(endpoint, "themes.catalog", {}), indent=2))
        elif args.apply:
            print(json.dumps(await ipc_call(endpoint, "themes.apply", {"id": args.apply}), indent=2))
        elif args.download:
            print(json.dumps(await ipc_call(endpoint, "themes.download", {"id": args.download, "apply": True}), indent=2))
        elif args.import_file:
            raw_json = Path(args.import_file).read_text(encoding="utf-8")
            print(json.dumps(await ipc_call(endpoint, "themes.import", {"json": raw_json, "apply": True}), indent=2))
        elif args.export_id:
            res = await ipc_call(endpoint, "themes.export", {"id": args.export_id})
            print(res.get("json", ""))
        else:
            print(json.dumps(await ipc_call(endpoint, "themes.list", {}), indent=2))
        return 0

    if cmd == "speak":
        res = await ipc_call(endpoint, "audio.create", {"text": args.text, "play": not args.no_play})
        print(json.dumps(res, indent=2))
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

    apps_p = sub.add_parser("apps", help="List or scan discovered desktop/web applications")
    apps_p.add_argument("--refresh", action="store_true")

    perm_p = sub.add_parser("permissions", help="Inspect or update app launch permissions")
    perm_p.add_argument("--app", dest="set_app", default="")
    perm_p.add_argument("--policy", choices=("ask", "always_allow", "deny"), default="")

    act_p = sub.add_parser("actions", help="Show recent app-launch action log")
    act_p.add_argument("--limit", type=int, default=30)

    sk_p = sub.add_parser("skills", help="View or regenerate automatic skills.md harness")
    sk_p.add_argument("--refresh", action="store_true")
    sk_p.add_argument("--raw", action="store_true", help="Print raw skills.md content")

    th_p = sub.add_parser("themes", help="Manage, download, import, or export themes")
    th_p.add_argument("--catalog", action="store_true")
    th_p.add_argument("--apply", default="")
    th_p.add_argument("--download", default="")
    th_p.add_argument("--import", dest="import_file", default="")
    th_p.add_argument("--export", dest="export_id", default="")

    sp_p = sub.add_parser("speak", help="Synthesize spoken audio / chime (Stage 3 Audio Creation)")
    sp_p.add_argument("text")
    sp_p.add_argument("--no-play", action="store_true")

    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run_cli(args))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
