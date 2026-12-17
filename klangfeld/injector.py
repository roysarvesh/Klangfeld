"""Cross-platform multi-tier text injector, selection grabber, and undo support."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Callable

from .platform import PlatformAdapter, PlatformCapabilities, get_adapter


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
    def __init__(
        self,
        caps: PlatformCapabilities,
        adapter: PlatformAdapter | None = None,
        runner: Callable[..., asyncio.Future] | None = None,
    ) -> None:
        self.caps = caps
        self.adapter = adapter or get_adapter(caps.os_name)
        self.run = runner or _run_cmd
        self.last_injected_chars: int = 0
        self.last_injected_method: str = ""

    async def set_clipboard(self, text: str) -> bool:
        cmd = self.adapter.clipboard_write_cmd(self.caps)
        if not cmd:
            return False
        rc, _, _ = await self.run(cmd, stdin_bytes=text.encode("utf-8"), timeout=4.0)
        return rc == 0

    async def press_enter(self) -> bool:
        cmd = self.adapter.press_enter_cmd(self.caps)
        if not cmd:
            return False
        rc, _, _ = await self.run(cmd, timeout=3.0)
        return rc == 0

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

        if tier in ("wtype", "ydotool", "xdotool") or paste_shortcut == "type":
            direct = self.adapter.direct_type_cmd(self.caps, text, tier)
            if direct:
                cmd, method = direct
                rc, _, _ = await self.run(cmd, timeout=8.0)
                if rc == 0:
                    self.last_injected_chars = len(text)
                    self.last_injected_method = method
                    if press_enter:
                        await self.press_enter()
                    return InjectionResult(ok=True, method=method, chars=len(text))

        # Clipboard + OS paste keystroke
        clip_ok = await self.set_clipboard(text)
        if clip_ok:
            await asyncio.sleep(0.05)
            paste_info = self.adapter.paste_keystroke_cmd(self.caps, shortcut)
            if paste_info:
                cmd, method = paste_info
                rc, _, _ = await self.run(cmd, timeout=4.0)
                if rc == 0:
                    self.last_injected_chars = len(text)
                    self.last_injected_method = method
                    if press_enter:
                        await asyncio.sleep(0.04)
                        await self.press_enter()
                    return InjectionResult(ok=True, method=method, chars=len(text))

        # Direct typing fallback
        direct = self.adapter.direct_type_cmd(self.caps, text, tier)
        if direct:
            cmd, method = direct
            rc, _, _ = await self.run(cmd, timeout=8.0)
            if rc == 0:
                self.last_injected_chars = len(text)
                self.last_injected_method = method
                if press_enter:
                    await self.press_enter()
                return InjectionResult(ok=True, method=method, chars=len(text))

        if clip_ok:
            self.last_injected_chars = len(text)
            self.last_injected_method = "clipboard-fallback"
            return InjectionResult(ok=True, method="clipboard-fallback", chars=len(text))

        return InjectionResult(ok=False, method="none", error="No working text injector or clipboard utility")

    async def grab_selection(self) -> str:
        prim = self.adapter.primary_read_cmd(self.caps)
        if prim:
            rc, out, _ = await self.run(prim, timeout=3.0)
            if rc == 0 and out.strip():
                return out.strip()
        read_cmd = self.adapter.clipboard_read_cmd(self.caps)
        if read_cmd:
            rc, out, _ = await self.run(read_cmd, timeout=3.0)
            if rc == 0:
                return out.strip()
        return ""

    async def undo_last_injection(self) -> InjectionResult:
        if self.last_injected_method == "clipboard":
            return InjectionResult(ok=False, method="undo", error="Last injection was clipboard-only")
        undo_info = self.adapter.undo_cmd(self.caps)
        if not undo_info:
            return InjectionResult(ok=False, method="undo", error="No injector available for undo")
        cmd, method = undo_info
        rc, _, _ = await self.run(cmd, timeout=3.0)
        return InjectionResult(ok=(rc == 0), method=method)
