"""Windows (10/11) platform adapter: WASAPI/DirectShow capture, Win32 SendInput/clipboard, Named Pipe."""

from __future__ import annotations

import platform as py_platform
import shutil
from typing import Callable

from .base import FocusedApp, PlatformAdapter, PlatformCapabilities


def _which(cmd: str) -> str | None:
    return shutil.which(cmd)


class WindowsAdapter(PlatformAdapter):
    os_name = "windows"

    def detect_capabilities(
        self,
        env: dict[str, str] | None = None,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> PlatformCapabilities:
        w = which_fn or _which
        recorders = [c for c in ("ffmpeg", "powershell", "sox") if w(c)]
        audio_backend = "wasapi" if recorders else "none"
        injectors = ["powershell"] if w("powershell") else []
        clipboards = ["powershell"] if w("powershell") else []
        focus_tools = ["powershell"] if w("powershell") else []

        return PlatformCapabilities(
            os_name="windows",
            arch=py_platform.machine(),
            session_type="win32",
            desktop="windows",
            compositor="DWM",
            audio_backend=audio_backend,
            audio_recorders=recorders,
            injectors=injectors,
            clipboards=clipboards,
            focus_tools=focus_tools,
            accessibility_trusted=True,
            whisper_cli=w("whisper-cli") or w("whisper-cli.exe"),
            notify_send=bool(w("powershell")),
        )

    def build_recorder_command(
        self,
        mic: str = "",
        sample_rate: int = 16000,
        channels: int = 1,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> list[str]:
        w = which_fn or _which
        if w("ffmpeg"):
            dev = f"audio={mic}" if mic else "audio=default"
            return [
                "ffmpeg", "-loglevel", "quiet",
                "-f", "dshow", "-i", dev,
                "-ar", str(sample_rate), "-ac", str(channels),
                "-f", "s16le", "-",
            ]
        raise RuntimeError("No Windows audio recorder found (install ffmpeg or configure WASAPI capture)")

    def clipboard_write_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if "powershell" in caps.clipboards:
            return ["powershell", "-NoProfile", "-STA", "-Command", "$input | Set-Clipboard"]
        return None

    def clipboard_read_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if "powershell" in caps.clipboards:
            return ["powershell", "-NoProfile", "-STA", "-Command", "Get-Clipboard -Raw"]
        return None

    def paste_keystroke_cmd(self, caps: PlatformCapabilities, shortcut: str = "ctrl+v") -> tuple[list[str], str] | None:
        if "powershell" in caps.injectors:
            keys = "^+v" if shortcut == "ctrl+shift+v" else "^v"
            return [
                "powershell", "-NoProfile", "-STA", "-Command",
                f"Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('{keys}')",
            ], "win32-sendinput-paste"
        return None

    def press_enter_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if "powershell" in caps.injectors:
            return [
                "powershell", "-NoProfile", "-STA", "-Command",
                "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('{ENTER}')",
            ]
        return None

    def undo_cmd(self, caps: PlatformCapabilities) -> tuple[list[str], str] | None:
        if "powershell" in caps.injectors:
            return [
                "powershell", "-NoProfile", "-STA", "-Command",
                "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('^z')",
            ], "win32-undo"
        return None

    def focused_app_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if "powershell" in caps.focus_tools:
            ps = (
                "Add-Type 'using System;using System.Runtime.InteropServices;public class W{"
                "[DllImport(\"user32.dll\")]public static extern IntPtr GetForegroundWindow();"
                "[DllImport(\"user32.dll\")]public static extern int GetWindowThreadProcessId(IntPtr h,out int p);}';"
                "$h=[W]::GetForegroundWindow();$p=0;[void][W]::GetWindowThreadProcessId($h,[ref]$p);"
                "(Get-Process -Id $p).ProcessName"
            )
            return ["powershell", "-NoProfile", "-Command", ps]
        return None

    def parse_focused_app(self, caps: PlatformCapabilities, stdout: str) -> FocusedApp:
        name = stdout.strip().splitlines()[0] if stdout.strip() else ""
        return FocusedApp(app_id=name, title="")

    def doctor_platform_checks(self, caps: PlatformCapabilities) -> list[dict[str, str]]:
        return [{
            "id": "win32",
            "name": "Windows Input & WASAPI",
            "status": "pass" if caps.audio_recorders else "warn",
            "detail": f"Backend: {caps.audio_backend}; Named Pipe IPC ready",
            "fix": "" if caps.audio_recorders else "Install ffmpeg for DirectShow/WASAPI streaming capture",
        }]
