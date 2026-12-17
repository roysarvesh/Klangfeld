"""Platform adapter factory."""

from __future__ import annotations

from ..config import current_os
from .base import FocusedApp, PlatformAdapter, PlatformCapabilities
from .linux import LinuxAdapter
from .macos import MacOSAdapter
from .windows import WindowsAdapter


def get_adapter(os_name: str | None = None) -> PlatformAdapter:
    o = os_name or current_os()
    if o == "macos":
        return MacOSAdapter()
    if o == "windows":
        return WindowsAdapter()
    return LinuxAdapter()


__all__ = [
    "FocusedApp",
    "LinuxAdapter",
    "MacOSAdapter",
    "PlatformAdapter",
    "PlatformCapabilities",
    "WindowsAdapter",
    "get_adapter",
]
