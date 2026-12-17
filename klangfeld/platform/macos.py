"""macOS (Apple Silicon & Intel) platform adapter."""

from __future__ import annotations

import platform as py_platform
import shutil
import subprocess
from typing import Callable

from .base import FocusedApp, PlatformAdapter, PlatformCapabilities


def _which(cmd: str) -> str | None:
    return shutil.which(cmd)


def check_ax_trusted() -> bool:
    """Check macOS Accessibility permission via ApplicationServices AXIsProcessTrusted."""
    try:
        import ctypes
        app_svc = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        app_svc.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(app_svc.AXIsProcessTrusted())
    except Exception:
        return False


class MacOSAdapter(PlatformAdapter):
    os_name = "macos"

    def detect_capabilities(
        self,
        env: dict[str, str] | None = None,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> PlatformCapabilities:
        w = which_fn or _which
        recorders = [c for c in ("ffmpeg", "sox", "rec") if w(c)]
        audio_backend = "coreaudio" if recorders else "none"
        injectors = [c for c in ("osascript", "cliclick") if w(c)]
        clipboards = [c for c in ("pbcopy",) if w(c)]
        focus_tools = [c for c in ("osascript",) if w(c)]

        return PlatformCapabilities(
            os_name="macos",
            arch=py_platform.machine(),
            session_type="aqua",
            desktop="macos",
            compositor="Quartz",
            audio_backend=audio_backend,
            audio_recorders=recorders,
            injectors=injectors,
            clipboards=clipboards,
            focus_tools=focus_tools,
            accessibility_trusted=check_ax_trusted(),
            whisper_cli=w("whisper-cli") or w("whisper-cpp"),
            notify_send=bool(w("osascript")),
        )

    def build_recorder_command(
        self,
        mic: str = "",
        sample_rate: int = 16000,
        channels: int = 1,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> list[str]:
        w = which_fn or _which
        if w("rec"):
            return ["rec", "-q", "-t", "raw", "-b", "16", "-e", "signed-integer", "-r", str(sample_rate), "-c", str(channels), "-"]
        if w("sox"):
            return ["sox", "-q", "-d", "-t", "raw", "-b", "16", "-e", "signed-integer", "-r", str(sample_rate), "-c", str(channels), "-"]
        if w("ffmpeg"):
            dev = f":{mic}" if mic else ":0"
            return ["ffmpeg", "-loglevel", "quiet", "-f", "avfoundation", "-i", dev, "-ar", str(sample_rate), "-ac", str(channels), "-f", "s16le", "-"]
        raise RuntimeError("No macOS CoreAudio/AVFoundation recorder found (install sox or ffmpeg)")

    def clipboard_write_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        return ["pbcopy"] if "pbcopy" in caps.clipboards else None

    def clipboard_read_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        return ["pbpaste"] if shutil.which("pbpaste") else None

    def paste_keystroke_cmd(self, caps: PlatformCapabilities, shortcut: str = "ctrl+v") -> tuple[list[str], str] | None:
        if "osascript" in caps.injectors:
            return [
                "osascript",
                "-e",
                'tell application "System Events" to keystroke "v" using command down',
            ], "cgevent-osascript-paste"
        return None

    def press_enter_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if "osascript" in caps.injectors:
            return ["osascript", "-e", 'tell application "System Events" to key code 36']
        return None

    def undo_cmd(self, caps: PlatformCapabilities) -> tuple[list[str], str] | None:
        if "osascript" in caps.injectors:
            return [
                "osascript",
                "-e",
                'tell application "System Events" to keystroke "z" using command down',
            ], "osascript-undo"
        return None

    def focused_app_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        if "osascript" in caps.focus_tools:
            return [
                "osascript",
                "-e",
                'tell application "System Events" to get {name, title of front window} of first application process whose frontmost is true',
            ]
        return None

    def parse_focused_app(self, caps: PlatformCapabilities, stdout: str) -> FocusedApp:
        parts = [p.strip() for p in stdout.split(",", 1)]
        if parts and parts[0]:
            return FocusedApp(app_id=parts[0], title=parts[1] if len(parts) > 1 else "")
        return FocusedApp()

    def notify(self, title: str, body: str) -> None:
        if shutil.which("osascript"):
            try:
                subprocess.Popen(
                    ["osascript", "-e", f'display notification "{body}" with title "{title}"'],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass

    def doctor_platform_checks(self, caps: PlatformCapabilities) -> list[dict[str, str]]:
        if caps.accessibility_trusted:
            return [{
                "id": "accessibility",
                "name": "macOS Accessibility (AXIsProcessTrusted)",
                "status": "pass",
                "detail": "Accessibility permission granted for global hotkeys & CGEvent paste",
                "fix": "",
            }]
        return [{
            "id": "accessibility",
            "name": "macOS Accessibility (AXIsProcessTrusted)",
            "status": "fail",
            "detail": "Accessibility permission not granted; CGEvent paste & global hotkeys will be blocked.",
            "fix": "System Settings -> Privacy & Security -> Accessibility -> enable Klangfeld / Terminal",
        }]
