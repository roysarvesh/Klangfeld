"""Session & Capability Detector for Ubuntu 22.04+ (Wayland & X11)."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class Capabilities:
    session_type: str  # "wayland" | "x11" | "tty" | "unknown"
    desktop: str       # "gnome" | "kde" | "hyprland" | "sway" | "xfce" | "unknown"
    compositor: str    # specific compositor/WM name
    audio_backend: str # "pipewire" | "pulseaudio" | "alsa" | "none"
    audio_recorders: list[str] = field(default_factory=list)
    injectors: list[str] = field(default_factory=list)
    clipboards: list[str] = field(default_factory=list)
    focus_tools: list[str] = field(default_factory=list)
    evdev_available: bool = False
    uinput_writable: bool = False
    ydotoold_running: bool = False
    portal_global_shortcuts: bool = False
    whisper_cli: str | None = None
    notify_send: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def _which(cmd: str) -> str | None:
    return shutil.which(cmd)


def detect_session_type(env: dict[str, str] | None = None) -> str:
    e = env if env is not None else os.environ
    st = (e.get("XDG_SESSION_TYPE") or "").strip().lower()
    if st in ("wayland", "x11", "tty"):
        return st
    if e.get("WAYLAND_DISPLAY"):
        return "wayland"
    if e.get("DISPLAY"):
        return "x11"
    return "unknown"


def detect_desktop(env: dict[str, str] | None = None) -> tuple[str, str]:
    e = env if env is not None else os.environ
    if e.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland", "Hyprland"
    if e.get("SWAYSOCK"):
        return "sway", "Sway"

    raw = (
        e.get("XDG_CURRENT_DESKTOP")
        or e.get("XDG_SESSION_DESKTOP")
        or e.get("DESKTOP_SESSION")
        or ""
    ).lower()

    if "hyprland" in raw:
        return "hyprland", "Hyprland"
    if "sway" in raw:
        return "sway", "Sway"
    if "kde" in raw or "plasma" in raw:
        return "kde", "KWin"
    if "gnome" in raw or "ubuntu" in raw or "unity" in raw:
        return "gnome", "Mutter"
    if "xfce" in raw:
        return "xfce", "Xfwm4"
    if "i3" in raw:
        return "i3", "i3"
    return (raw or "unknown"), (raw or "unknown")


def detect_audio_backend(which_fn: Callable[[str], str | None] = _which) -> tuple[str, list[str]]:
    recorders: list[str] = []
    for cmd in ("pw-record", "parec", "arecord"):
        if which_fn(cmd):
            recorders.append(cmd)

    if "pw-record" in recorders:
        return "pipewire", recorders
    if "parec" in recorders:
        return "pulseaudio", recorders
    if "arecord" in recorders:
        return "alsa", recorders
    return "none", recorders


def _is_process_running(name: str) -> bool:
    try:
        r = subprocess.run(
            ["pgrep", "-x", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
        return r.returncode == 0
    except Exception:
        return False


def _has_readable_evdev() -> bool:
    inp = Path("/dev/input")
    if not inp.exists():
        return False
    for p in inp.glob("event*"):
        if os.access(p, os.R_OK):
            return True
    return False


def _check_portal_shortcuts() -> bool:
    try:
        r = subprocess.run(
            [
                "busctl",
                "--user",
                "introspect",
                "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.GlobalShortcuts",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
        return r.returncode == 0
    except Exception:
        return False


def detect_capabilities(
    env: dict[str, str] | None = None,
    which_fn: Callable[[str], str | None] = _which,
) -> Capabilities:
    session_type = detect_session_type(env)
    desktop, compositor = detect_desktop(env)
    audio_backend, audio_recorders = detect_audio_backend(which_fn)

    injectors = [c for c in ("wtype", "ydotool", "dotool", "xdotool") if which_fn(c)]
    clipboards = [c for c in ("wl-copy", "xclip", "xsel") if which_fn(c)]
    focus_tools = [
        c for c in ("hyprctl", "swaymsg", "xdotool", "kdotool", "gdbus") if which_fn(c)
    ]

    whisper_cli = which_fn("whisper-cli") or which_fn("whisper-cpp") or which_fn("main")

    return Capabilities(
        session_type=session_type,
        desktop=desktop,
        compositor=compositor,
        audio_backend=audio_backend,
        audio_recorders=audio_recorders,
        injectors=injectors,
        clipboards=clipboards,
        focus_tools=focus_tools,
        evdev_available=_has_readable_evdev(),
        uinput_writable=os.access("/dev/uinput", os.W_OK) if Path("/dev/uinput").exists() else False,
        ydotoold_running=_is_process_running("ydotoold"),
        portal_global_shortcuts=_check_portal_shortcuts() if session_type == "wayland" else False,
        whisper_cli=whisper_cli,
        notify_send=bool(which_fn("notify-send")),
    )
