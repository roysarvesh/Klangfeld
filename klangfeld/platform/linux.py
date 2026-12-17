"""Linux (Ubuntu 22.04+, Wayland & X11) platform adapter."""

from __future__ import annotations

import json
import os
import platform as py_platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from .base import FocusedApp, PlatformAdapter, PlatformCapabilities


def _which(cmd: str) -> str | None:
    return shutil.which(cmd)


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
    return any(os.access(p, os.R_OK) for p in inp.glob("event*"))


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


class LinuxAdapter(PlatformAdapter):
    os_name = "linux"

    def detect_capabilities(
        self,
        env: dict[str, str] | None = None,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> PlatformCapabilities:
        e = env if env is not None else os.environ
        w = which_fn or _which

        st = (e.get("XDG_SESSION_TYPE") or "").strip().lower()
        if st not in ("wayland", "x11", "tty"):
            st = "wayland" if e.get("WAYLAND_DISPLAY") else ("x11" if e.get("DISPLAY") else "unknown")

        desktop, compositor = "unknown", "unknown"
        if e.get("HYPRLAND_INSTANCE_SIGNATURE"):
            desktop, compositor = "hyprland", "Hyprland"
        elif e.get("SWAYSOCK"):
            desktop, compositor = "sway", "Sway"
        else:
            raw = (
                e.get("XDG_CURRENT_DESKTOP")
                or e.get("XDG_SESSION_DESKTOP")
                or e.get("DESKTOP_SESSION")
                or ""
            ).lower()
            if "hyprland" in raw:
                desktop, compositor = "hyprland", "Hyprland"
            elif "sway" in raw:
                desktop, compositor = "sway", "Sway"
            elif "kde" in raw or "plasma" in raw:
                desktop, compositor = "kde", "KWin"
            elif "gnome" in raw or "ubuntu" in raw or "unity" in raw:
                desktop, compositor = "gnome", "Mutter"
            elif "xfce" in raw:
                desktop, compositor = "xfce", "Xfwm4"

        recorders = [c for c in ("pw-record", "parec", "arecord") if w(c)]
        audio_backend = (
            "pipewire" if "pw-record" in recorders
            else "pulseaudio" if "parec" in recorders
            else "alsa" if "arecord" in recorders
            else "none"
        )

        injectors = [c for c in ("wtype", "ydotool", "dotool", "xdotool") if w(c)]
        clipboards = [c for c in ("wl-copy", "xclip", "xsel") if w(c)]
        focus_tools = [c for c in ("hyprctl", "swaymsg", "xdotool", "kdotool", "gdbus") if w(c)]

        return PlatformCapabilities(
            os_name="linux",
            arch=py_platform.machine(),
            session_type=st,
            desktop=desktop,
            compositor=compositor,
            audio_backend=audio_backend,
            audio_recorders=recorders,
            injectors=injectors,
            clipboards=clipboards,
            focus_tools=focus_tools,
            evdev_available=_has_readable_evdev(),
            uinput_writable=os.access("/dev/uinput", os.W_OK) if Path("/dev/uinput").exists() else False,
            ydotoold_running=_is_process_running("ydotoold"),
            portal_global_shortcuts=_check_portal_shortcuts() if st == "wayland" else False,
            accessibility_trusted=True,
            whisper_cli=w("whisper-cli") or w("whisper-cpp") or w("main"),
            notify_send=bool(w("notify-send")),
        )

    def build_recorder_command(
        self,
        mic: str = "",
        sample_rate: int = 16000,
        channels: int = 1,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> list[str]:
        w = which_fn or _which
        if w("pw-record"):
            cmd = ["pw-record", "--rate", str(sample_rate), "--channels", str(channels), "--format", "s16"]
            if mic:
                cmd.extend(["--target", mic])
            cmd.append("-")
            return cmd
        if w("parec"):
            cmd = ["parec", f"--rate={sample_rate}", f"--channels={channels}", "--format=s16le", "--raw"]
            if mic:
                cmd.append(f"--device={mic}")
            return cmd
        if w("arecord"):
            cmd = ["-q", "-f", "S16_LE", "-r", str(sample_rate), "-c", str(channels), "-t", "raw"]
            if mic and mic.startswith(("hw:", "plughw:", "default", "pulse")):
                cmd.extend(["-D", mic])
            return ["arecord", *cmd, "-"]
        raise RuntimeError("No audio recorder found (install pipewire-bin, pulseaudio-utils, or alsa-utils)")

    def list_microphones(self) -> list[dict[str, str]]:
        devices: list[dict[str, str]] = []
        if not shutil.which("pactl"):
            return devices
        try:
            r = subprocess.run(["pactl", "list", "sources"], capture_output=True, text=True, timeout=3, check=False)
            if r.returncode != 0:
                return devices
            cur: dict[str, str] = {}
            for line in r.stdout.splitlines():
                s = line.strip()
                if s.startswith("Source #"):
                    if cur.get("name") and ".monitor" not in cur["name"]:
                        devices.append({"id": cur["name"], "name": cur["name"], "description": cur.get("desc", cur["name"]), "backend": "pulse"})
                    cur = {}
                elif s.startswith("Name:"):
                    cur["name"] = s.split(":", 1)[1].strip()
                elif s.startswith("Description:"):
                    cur["desc"] = s.split(":", 1)[1].strip()
            if cur.get("name") and ".monitor" not in cur["name"]:
                devices.append({"id": cur["name"], "name": cur["name"], "description": cur.get("desc", cur["name"]), "backend": "pulse"})
        except Exception:
            pass
        return devices

    def clipboard_write_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if caps.session_type == "wayland" and "wl-copy" in caps.clipboards:
            return ["wl-copy"]
        if "xclip" in caps.clipboards:
            return ["xclip", "-selection", "clipboard"]
        if "xsel" in caps.clipboards:
            return ["xsel", "--clipboard", "--input"]
        if "wl-copy" in caps.clipboards:
            return ["wl-copy"]
        return None

    def clipboard_read_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if caps.session_type == "wayland" and shutil.which("wl-paste"):
            return ["wl-paste", "--no-newline"]
        if "xclip" in caps.clipboards:
            return ["xclip", "-o", "-selection", "clipboard"]
        if "xsel" in caps.clipboards:
            return ["xsel", "--clipboard", "--output"]
        if shutil.which("wl-paste"):
            return ["wl-paste", "--no-newline"]
        return None

    def primary_read_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if caps.session_type == "wayland" and shutil.which("wl-paste"):
            return ["wl-paste", "--primary", "--no-newline"]
        if "xclip" in caps.clipboards:
            return ["xclip", "-o", "-selection", "primary"]
        if "xsel" in caps.clipboards:
            return ["xsel", "--primary", "--output"]
        return None

    def paste_keystroke_cmd(self, caps: PlatformCapabilities, shortcut: str = "ctrl+v") -> tuple[list[str], str] | None:
        shift = shortcut == "ctrl+shift+v"
        if caps.session_type == "wayland":
            if "wtype" in caps.injectors:
                cmd = ["wtype", "-M", "ctrl"]
                if shift:
                    cmd.extend(["-M", "shift"])
                cmd.extend(["-k", "v"])
                if shift:
                    cmd.extend(["-m", "shift"])
                cmd.extend(["-m", "ctrl"])
                return cmd, "wtype-paste"
            if "ydotool" in caps.injectors and (caps.ydotoold_running or caps.uinput_writable):
                keys = ["29:1", "42:1", "47:1", "47:0", "42:0", "29:0"] if shift else ["29:1", "47:1", "47:0", "29:0"]
                return ["ydotool", "key", *keys], "ydotool-paste"
        else:
            if "xdotool" in caps.injectors:
                key = "ctrl+shift+v" if shift else "ctrl+v"
                return ["xdotool", "key", "--clearmodifiers", key], "xdotool-paste"
            if "ydotool" in caps.injectors and (caps.ydotoold_running or caps.uinput_writable):
                keys = ["29:1", "42:1", "47:1", "47:0", "42:0", "29:0"] if shift else ["29:1", "47:1", "47:0", "29:0"]
                return ["ydotool", "key", *keys], "ydotool-paste"
        return None

    def direct_type_cmd(self, caps: PlatformCapabilities, text: str, tier: str = "auto") -> tuple[list[str], str] | None:
        candidates = (
            [tier]
            if tier in ("wtype", "ydotool", "xdotool")
            else (["wtype", "ydotool", "xdotool"] if caps.session_type == "wayland" else ["xdotool", "ydotool"])
        )
        for tool in candidates:
            if tool not in caps.injectors:
                continue
            if tool == "wtype":
                return ["wtype", "--", text], "wtype"
            if tool == "ydotool" and (caps.ydotoold_running or caps.uinput_writable):
                return ["ydotool", "type", "--", text], "ydotool"
            if tool == "xdotool":
                return ["xdotool", "type", "--clearmodifiers", "--delay", "1", "--", text], "xdotool"
        return None

    def press_enter_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if caps.session_type == "wayland":
            if "wtype" in caps.injectors:
                return ["wtype", "-k", "Return"]
            if "ydotool" in caps.injectors:
                return ["ydotool", "key", "28:1", "28:0"]
        if "xdotool" in caps.injectors:
            return ["xdotool", "key", "Return"]
        return None

    def undo_cmd(self, caps: PlatformCapabilities) -> tuple[list[str], str] | None:
        if caps.session_type == "wayland":
            if "wtype" in caps.injectors:
                return ["wtype", "-M", "ctrl", "-k", "z", "-m", "ctrl"], "wtype-undo"
            if "ydotool" in caps.injectors and (caps.ydotoold_running or caps.uinput_writable):
                return ["ydotool", "key", "29:1", "44:1", "44:0", "29:0"], "ydotool-undo"
        elif "xdotool" in caps.injectors:
            return ["xdotool", "key", "--clearmodifiers", "ctrl+z"], "xdotool-undo"
        return None

    def focused_app_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if caps.desktop == "hyprland" and "hyprctl" in caps.focus_tools:
            return ["hyprctl", "activewindow", "-j"]
        if caps.desktop == "sway" and "swaymsg" in caps.focus_tools:
            return ["swaymsg", "-t", "get_tree"]
        if caps.session_type == "x11" and "xdotool" in caps.focus_tools:
            return ["sh", "-c", "id=$(xdotool getactivewindow); xdotool getwindowclassname $id; xdotool getwindowname $id"]
        return None

    def parse_focused_app(self, caps: PlatformCapabilities, stdout: str) -> FocusedApp:
        try:
            if caps.desktop == "hyprland":
                d = json.loads(stdout)
                return FocusedApp(app_id=str(d.get("class") or d.get("initialClass") or ""), title=str(d.get("title") or ""))
            if caps.desktop == "sway":
                node = _find_sway_focused(json.loads(stdout))
                if node:
                    app = node.get("app_id") or (node.get("window_properties") or {}).get("class") or ""
                    return FocusedApp(app_id=str(app), title=str(node.get("name") or ""))
            lines = [l.strip() for l in stdout.splitlines() if l.strip()]
            if lines:
                return FocusedApp(app_id=lines[0], title=lines[1] if len(lines) > 1 else "")
        except Exception:
            pass
        return FocusedApp()

    def notify(self, title: str, body: str) -> None:
        if shutil.which("notify-send"):
            try:
                subprocess.Popen(["notify-send", title, body], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass

    def doctor_platform_checks(self, caps: PlatformCapabilities) -> list[dict[str, str]]:
        checks: list[dict[str, str]] = []
        if caps.evdev_available:
            checks.append({"id": "hotkeys", "name": "Hold-to-Talk Hotkeys", "status": "pass", "detail": "evdev /dev/input/event* readable", "fix": ""})
        elif caps.portal_global_shortcuts:
            checks.append({"id": "hotkeys", "name": "Hold-to-Talk Hotkeys", "status": "pass", "detail": "xdg-desktop-portal GlobalShortcuts available", "fix": ""})
        else:
            checks.append({
                "id": "hotkeys",
                "name": "Hold-to-Talk Hotkeys",
                "status": "warn",
                "detail": "/dev/input/event* not readable; bind `klangfeld-ctl toggle` or add user to input group.",
                "fix": "sudo usermod -aG input $USER (re-login) OR bind `klangfeld-ctl toggle` in DE/WM shortcuts.",
            })
        return checks


def _find_sway_focused(node: dict[str, Any]) -> dict[str, Any] | None:
    if node.get("focused"):
        return node
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        found = _find_sway_focused(child)
        if found:
            return found
    return None
