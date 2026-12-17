"""Abstract cross-platform OS adapter & capabilities schema."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable


@dataclass
class PlatformCapabilities:
    os_name: str               # "linux" | "macos" | "windows"
    arch: str                  # "x86_64" | "arm64" | ...
    session_type: str          # "wayland" | "x11" | "aqua" | "win32" | "unknown"
    desktop: str               # "gnome" | "kde" | "hyprland" | "sway" | "macos" | "windows"
    compositor: str            # "Mutter" | "KWin" | "Hyprland" | "Sway" | "Quartz" | "DWM"
    audio_backend: str         # "pipewire" | "pulseaudio" | "alsa" | "coreaudio" | "wasapi" | "none"
    audio_recorders: list[str] = field(default_factory=list)
    injectors: list[str] = field(default_factory=list)
    clipboards: list[str] = field(default_factory=list)
    focus_tools: list[str] = field(default_factory=list)
    evdev_available: bool = False
    uinput_writable: bool = False
    ydotoold_running: bool = False
    portal_global_shortcuts: bool = False
    accessibility_trusted: bool = True  # macOS AXIsProcessTrusted
    whisper_cli: str | None = None
    notify_send: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FocusedApp:
    app_id: str = ""
    title: str = ""


class PlatformAdapter:
    """Base interface implemented by LinuxAdapter, MacOSAdapter, and WindowsAdapter."""

    os_name: str = "linux"

    def detect_capabilities(
        self,
        env: dict[str, str] | None = None,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> PlatformCapabilities:
        raise NotImplementedError

    def build_recorder_command(
        self,
        mic: str = "",
        sample_rate: int = 16000,
        channels: int = 1,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> list[str]:
        raise NotImplementedError

    def list_microphones(self) -> list[dict[str, str]]:
        return []

    def clipboard_write_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        return None

    def clipboard_read_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        return None

    def primary_read_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        return None

    def paste_keystroke_cmd(self, caps: PlatformCapabilities, shortcut: str = "ctrl+v") -> tuple[list[str], str] | None:
        return None

    def direct_type_cmd(self, caps: PlatformCapabilities, text: str, tier: str = "auto") -> tuple[list[str], str] | None:
        return None

    def press_enter_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        return None

    def undo_cmd(self, caps: PlatformCapabilities) -> tuple[list[str], str] | None:
        return None

    def focused_app_cmd(self, caps: PlatformCapabilities) -> list[str] | None:
        return None

    def parse_focused_app(self, caps: PlatformCapabilities, stdout: str) -> FocusedApp:
        return FocusedApp()

    def notify(self, title: str, body: str) -> None:
        pass

    def doctor_platform_checks(self, caps: PlatformCapabilities) -> list[dict[str, str]]:
        return []
