"""Active window detection & Context-/App-Aware Profile resolution."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any, Callable

from .config import VoxaConfig
from .detector import Capabilities


@dataclass
class FocusedApp:
    app_id: str = ""
    title: str = ""


@dataclass
class EffectiveProfile:
    profile_name: str
    mode: str
    auto_paste: bool
    paste_shortcut: str
    ai_clean: bool
    matched_app: str


async def _run_json_or_text(cmd: list[str], timeout: float = 2.0) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out_b, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    return proc.returncode or 0, out_b.decode("utf-8", errors="replace").strip()


async def detect_focused_app(
    caps: Capabilities,
    runner: Callable[..., Any] | None = None,
) -> FocusedApp:
    """Detect currently focused window app_id/WM_CLASS and title across Wayland & X11."""
    run = runner or _run_json_or_text
    try:
        if caps.desktop == "hyprland" and "hyprctl" in caps.focus_tools:
            rc, out = await run(["hyprctl", "activewindow", "-j"])
            if rc == 0 and out:
                data = json.loads(out)
                return FocusedApp(
                    app_id=str(data.get("class") or data.get("initialClass") or ""),
                    title=str(data.get("title") or ""),
                )

        if caps.desktop == "sway" and "swaymsg" in caps.focus_tools:
            rc, out = await run(["swaymsg", "-t", "get_tree"])
            if rc == 0 and out:
                tree = json.loads(out)
                node = _find_sway_focused(tree)
                if node:
                    app = node.get("app_id") or (node.get("window_properties") or {}).get("class") or ""
                    return FocusedApp(app_id=str(app), title=str(node.get("name") or ""))

        if caps.session_type == "x11" and "xdotool" in caps.focus_tools:
            rc, wid = await run(["xdotool", "getactivewindow"])
            if rc == 0 and wid:
                rc1, cls = await run(["xdotool", "getwindowclassname", wid])
                rc2, title = await run(["xdotool", "getwindowname", wid])
                return FocusedApp(
                    app_id=cls if rc1 == 0 else "",
                    title=title if rc2 == 0 else "",
                )

        if caps.desktop == "kde" and "kdotool" in caps.focus_tools:
            rc, wid = await run(["kdotool", "getactivewindow"])
            if rc == 0 and wid:
                rc1, cls = await run(["kdotool", "getwindowclassname", wid])
                rc2, title = await run(["kdotool", "getwindowname", wid])
                return FocusedApp(
                    app_id=cls if rc1 == 0 else "",
                    title=title if rc2 == 0 else "",
                )
    except Exception:
        pass
    return FocusedApp()


def _find_sway_focused(node: dict[str, Any]) -> dict[str, Any] | None:
    if node.get("focused"):
        return node
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        found = _find_sway_focused(child)
        if found:
            return found
    return None


def resolve_profile(cfg: VoxaConfig, focused: FocusedApp) -> EffectiveProfile:
    """Resolve effective mode and paste behavior based on focused window & user profiles."""
    if cfg.app_profiles_enabled and (focused.app_id or focused.title):
        target = f"{focused.app_id} {focused.title}".strip()
        for prof in cfg.profiles:
            pattern = prof.get("match_app", "")
            if not pattern:
                continue
            try:
                if re.search(pattern, target):
                    return EffectiveProfile(
                        profile_name=str(prof.get("name", "Matched")),
                        mode=str(prof.get("mode", cfg.mode)),
                        auto_paste=bool(prof.get("auto_paste", cfg.auto_paste)),
                        paste_shortcut=str(prof.get("paste_shortcut", "auto")),
                        ai_clean=bool(prof.get("ai_clean", cfg.ai_clean)),
                        matched_app=focused.app_id or focused.title,
                    )
            except re.error:
                continue

    return EffectiveProfile(
        profile_name="Default",
        mode=cfg.mode,
        auto_paste=cfg.auto_paste,
        paste_shortcut="auto",
        ai_clean=cfg.ai_clean,
        matched_app=focused.app_id or "",
    )
