"""Multi-tier Linux text injector (Wayland & X11), selection grabber, and Undo support."""

from __future__ import annotations

import asyncio
import shutil
from dataclasses import dataclass
from typing import Callable

from .detector import Capabilities


@dataclass
class InjectionResult:
    ok: bool
    method: str
    error: str = ""
    chars: int = 0


async def _run_cmd(
    cmd: list[str],
    stdin_bytes: bytes | None = None,
    timeout: float = 8.0,
) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out_b, err_b = await asyncio.wait_for(proc.communicate(stdin_bytes), timeout=timeout)
    return (
        proc.returncode or 0,
        out_b.decode("utf-8", errors="replace"),
        err_b.decode("utf-8", errors="replace"),
    )


class TextInjector:
    """
    Multi-tier text injector for Ubuntu 22.04+ (Wayland & X11):
    Tier 1: Direct typing via wtype (Wayland wlroots), ydotool (Wayland+X11 uinput), or xdotool (X11).
    Tier 2: Clipboard (wl-copy / xclip / xsel) + paste keystroke (Ctrl+V or Ctrl+Shift+V).
    Tier 3: Clipboard-only fallback (never loses dictated text).
    """

    def __init__(
        self,
        caps: Capabilities,
        runner: Callable[..., asyncio.Future] | None = None,
    ) -> None:
        self.caps = caps
        self.run = runner or _run_cmd
        self.last_injected_chars: int = 0
        self.last_injected_method: str = ""

    def _clipboard_write_cmd(self) -> list[str] | None:
        if self.caps.session_type == "wayland" and "wl-copy" in self.caps.clipboards:
            return ["wl-copy"]
        if "xclip" in self.caps.clipboards:
            return ["xclip", "-selection", "clipboard"]
        if "xsel" in self.caps.clipboards:
            return ["xsel", "--clipboard", "--input"]
        if "wl-copy" in self.caps.clipboards:
            return ["wl-copy"]
        return None

    def _clipboard_read_cmd(self) -> list[str] | None:
        if self.caps.session_type == "wayland" and shutil.which("wl-paste"):
            return ["wl-paste", "--no-newline"]
        if "xclip" in self.caps.clipboards:
            return ["xclip", "-o", "-selection", "clipboard"]
        if "xsel" in self.caps.clipboards:
            return ["xsel", "--clipboard", "--output"]
        if shutil.which("wl-paste"):
            return ["wl-paste", "--no-newline"]
        return None

    def _primary_read_cmd(self) -> list[str] | None:
        if self.caps.session_type == "wayland" and shutil.which("wl-paste"):
            return ["wl-paste", "--primary", "--no-newline"]
        if "xclip" in self.caps.clipboards:
            return ["xclip", "-o", "-selection", "primary"]
        if "xsel" in self.caps.clipboards:
            return ["xsel", "--primary", "--output"]
        return None

    async def set_clipboard(self, text: str) -> bool:
        cmd = self._clipboard_write_cmd()
        if not cmd:
            return False
        rc, _, _ = await self.run(cmd, stdin_bytes=text.encode("utf-8"), timeout=4.0)
        return rc == 0

    async def _send_paste_keystroke(self, shortcut: str = "ctrl+v") -> str | None:
        shift = shortcut == "ctrl+shift+v"
        if self.caps.session_type == "wayland":
            if "wtype" in self.caps.injectors:
                cmd = ["wtype", "-M", "ctrl"]
                if shift:
                    cmd.extend(["-M", "shift"])
                cmd.extend(["-k", "v"])
                if shift:
                    cmd.extend(["-m", "shift"])
                cmd.extend(["-m", "ctrl"])
                rc, _, _ = await self.run(cmd, timeout=4.0)
                if rc == 0:
                    return "wtype-paste"
            if "ydotool" in self.caps.injectors and (
                self.caps.ydotoold_running or self.caps.uinput_writable
            ):
                # Linux evdev keycodes: 29=LEFTCTRL, 42=LEFTSHIFT, 47=V
                keys = ["29:1", "42:1", "47:1", "47:0", "42:0", "29:0"] if shift else ["29:1", "47:1", "47:0", "29:0"]
                rc, _, _ = await self.run(["ydotool", "key", *keys], timeout=4.0)
                if rc == 0:
                    return "ydotool-paste"
        else:
            if "xdotool" in self.caps.injectors:
                key = "ctrl+shift+v" if shift else "ctrl+v"
                rc, _, _ = await self.run(["xdotool", "key", "--clearmodifiers", key], timeout=4.0)
                if rc == 0:
                    return "xdotool-paste"
            if "ydotool" in self.caps.injectors and (
                self.caps.ydotoold_running or self.caps.uinput_writable
            ):
                keys = ["29:1", "42:1", "47:1", "47:0", "42:0", "29:0"] if shift else ["29:1", "47:1", "47:0", "29:0"]
                rc, _, _ = await self.run(["ydotool", "key", *keys], timeout=4.0)
                if rc == 0:
                    return "ydotool-paste"
        return None

    async def press_enter(self) -> bool:
        if self.caps.session_type == "wayland":
            if "wtype" in self.caps.injectors:
                rc, _, _ = await self.run(["wtype", "-k", "Return"], timeout=3.0)
                if rc == 0:
                    return True
            if "ydotool" in self.caps.injectors:
                rc, _, _ = await self.run(["ydotool", "key", "28:1", "28:0"], timeout=3.0)
                if rc == 0:
                    return True
        if "xdotool" in self.caps.injectors:
            rc, _, _ = await self.run(["xdotool", "key", "Return"], timeout=3.0)
            if rc == 0:
                return True
        return False

    async def inject(
        self,
        text: str,
        auto_paste: bool = True,
        tier: str = "auto",
        paste_shortcut: str = "auto",
        press_enter: bool = False,
    ) -> InjectionResult:
        if not text:
            return InjectionResult(ok=True, method="noop", chars=0)

        shortcut = "ctrl+v" if paste_shortcut == "auto" else paste_shortcut

        if not auto_paste or tier == "clipboard":
            ok = await self.set_clipboard(text)
            if ok:
                self.last_injected_chars = len(text)
                self.last_injected_method = "clipboard"
                return InjectionResult(ok=True, method="clipboard", chars=len(text))
            return InjectionResult(ok=False, method="clipboard", error="No clipboard tool available")

        # Direct type tier when explicitly requested or when paste_shortcut == "type"
        if tier in ("wtype", "ydotool", "xdotool") or paste_shortcut == "type":
            direct = await self._direct_type(text, tier)
            if direct.ok:
                self.last_injected_chars = len(text)
                self.last_injected_method = direct.method
                if press_enter:
                    await self.press_enter()
                return direct

        # Tier 2: Clipboard + Paste Keystroke (most reliable for Unicode/multiline on Linux)
        clip_ok = await self.set_clipboard(text)
        if clip_ok:
            await asyncio.sleep(0.05)
            pasted_by = await self._send_paste_keystroke(shortcut)
            if pasted_by:
                self.last_injected_chars = len(text)
                self.last_injected_method = pasted_by
                if press_enter:
                    await asyncio.sleep(0.04)
                    await self.press_enter()
                return InjectionResult(ok=True, method=pasted_by, chars=len(text))

        # Tier 1 fallback: direct typing if clipboard+paste failed
        direct = await self._direct_type(text, tier)
        if direct.ok:
            self.last_injected_chars = len(text)
            self.last_injected_method = direct.method
            if press_enter:
                await self.press_enter()
            return direct

        # Tier 3: Clipboard-only fallback
        if clip_ok:
            self.last_injected_chars = len(text)
            self.last_injected_method = "clipboard-fallback"
            return InjectionResult(ok=True, method="clipboard-fallback", chars=len(text))

        return InjectionResult(
            ok=False,
            method="none",
            error="No working text injector or clipboard utility found",
        )

    async def _direct_type(self, text: str, tier: str) -> InjectionResult:
        candidates = (
            [tier]
            if tier in ("wtype", "ydotool", "xdotool")
            else (["wtype", "ydotool", "xdotool"] if self.caps.session_type == "wayland" else ["xdotool", "ydotool"])
        )
        for tool in candidates:
            if tool not in self.caps.injectors:
                continue
            if tool == "wtype":
                rc, _, err = await self.run(["wtype", "--", text], timeout=8.0)
                if rc == 0:
                    return InjectionResult(ok=True, method="wtype", chars=len(text))
            elif tool == "ydotool" and (self.caps.ydotoold_running or self.caps.uinput_writable):
                rc, _, err = await self.run(["ydotool", "type", "--", text], timeout=8.0)
                if rc == 0:
                    return InjectionResult(ok=True, method="ydotool", chars=len(text))
            elif tool == "xdotool":
                rc, _, err = await self.run(
                    ["xdotool", "type", "--clearmodifiers", "--delay", "1", "--", text],
                    timeout=8.0,
                )
                if rc == 0:
                    return InjectionResult(ok=True, method="xdotool", chars=len(text))
        return InjectionResult(ok=False, method="direct", error="Direct typing unavailable")

    async def grab_selection(self) -> str:
        """Read currently selected text for Command Mode (primary selection first, then Ctrl+C)."""
        prim = self._primary_read_cmd()
        if prim:
            rc, out, _ = await self.run(prim, timeout=3.0)
            if rc == 0 and out.strip():
                return out.strip()

        # Fallback: send Ctrl+C and read clipboard
        if self.caps.session_type == "x11" and "xdotool" in self.caps.injectors:
            await self.run(["xdotool", "key", "--clearmodifiers", "ctrl+c"], timeout=3.0)
            await asyncio.sleep(0.15)
        elif self.caps.session_type == "wayland" and "wtype" in self.caps.injectors:
            await self.run(["wtype", "-M", "ctrl", "-k", "c", "-m", "ctrl"], timeout=3.0)
            await asyncio.sleep(0.15)

        read_cmd = self._clipboard_read_cmd()
        if read_cmd:
            rc, out, _ = await self.run(read_cmd, timeout=3.0)
            if rc == 0:
                return out.strip()
        return ""

    async def undo_last_injection(self) -> InjectionResult:
        """Attempt to undo the last injected text via Ctrl+Z (or Backspaces if typed)."""
        if self.last_injected_method == "clipboard":
            return InjectionResult(ok=False, method="undo", error="Last injection was clipboard-only")

        if self.caps.session_type == "wayland":
            if "wtype" in self.caps.injectors:
                rc, _, _ = await self.run(["wtype", "-M", "ctrl", "-k", "z", "-m", "ctrl"], timeout=3.0)
                if rc == 0:
                    return InjectionResult(ok=True, method="wtype-undo")
            if "ydotool" in self.caps.injectors and (
                self.caps.ydotoold_running or self.caps.uinput_writable
            ):
                # 29=LEFTCTRL, 44=Z
                rc, _, _ = await self.run(["ydotool", "key", "29:1", "44:1", "44:0", "29:0"], timeout=3.0)
                if rc == 0:
                    return InjectionResult(ok=True, method="ydotool-undo")
        else:
            if "xdotool" in self.caps.injectors:
                rc, _, _ = await self.run(["xdotool", "key", "--clearmodifiers", "ctrl+z"], timeout=3.0)
                if rc == 0:
                    return InjectionResult(ok=True, method="xdotool-undo")
        return InjectionResult(ok=False, method="undo", error="No injector available to send Ctrl+Z")
