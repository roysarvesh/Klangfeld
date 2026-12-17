"""Talk-key state machine (hold-to-talk, double-tap hands-free lock, release) & Linux backends."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Awaitable, Callable


class TalkKeyStateMachine:
    """
    Ports Voxa's exact hold-to-talk & double-tap hands-free lock state machine:
    - Hold >= tap_threshold_ms -> release stops and injects.
    - Double-tap (two taps < tap_threshold_ms within double_tap_ms) -> locks hands-free.
    - While locked, next tap/press-release stops and injects.
    """

    def __init__(
        self,
        hands_free: bool = True,
        tap_threshold_ms: int = 300,
        double_tap_ms: int = 700,
        on_start: Callable[[], Awaitable[None]] | None = None,
        on_stop: Callable[[], Awaitable[None]] | None = None,
        clock_ms: Callable[[], float] | None = None,
    ) -> None:
        self.hands_free = hands_free
        self.tap_threshold_ms = tap_threshold_ms
        self.double_tap_ms = double_tap_ms
        self.on_start = on_start
        self.on_stop = on_stop
        self.clock_ms = clock_ms or (lambda: time.monotonic() * 1000.0)

        self.active = False
        self.locked = False
        self.stop_next = False
        self._press_t0 = 0.0
        self._last_tap_t = -1_000_000.0

    async def press(self) -> str:
        """Handle talk-key down event. Returns action taken."""
        now = self.clock_ms()
        if self.locked:
            self.stop_next = True
            return "stop_armed"
        if not self.active:
            self.active = True
            self._press_t0 = now
            if self.on_start:
                await self.on_start()
            return "started"
        return "noop"

    async def release(self) -> str:
        """Handle talk-key up event. Returns action taken."""
        now = self.clock_ms()
        if self.locked:
            if self.stop_next:
                self.active = False
                self.locked = False
                self.stop_next = False
                if self.on_stop:
                    await self.on_stop()
                return "stopped_locked"
            return "locked_hold"

        if self.active:
            held = now - self._press_t0
            if (
                self.hands_free
                and held < self.tap_threshold_ms
                and (now - self._last_tap_t) < self.double_tap_ms
            ):
                self.locked = True
                self._last_tap_t = -1_000_000.0
                return "locked"

            if held < self.tap_threshold_ms:
                self._last_tap_t = now

            self.active = False
            self.locked = False
            self.stop_next = False
            if self.on_stop:
                await self.on_stop()
            return "stopped"
        return "noop"

    async def toggle(self) -> str:
        """Handle single-shot toggle (e.g. GlobalShortcuts / compositor keybind / UI button)."""
        if self.active or self.locked:
            self.active = False
            self.locked = False
            self.stop_next = False
            if self.on_stop:
                await self.on_stop()
            return "stopped"
        self.active = True
        self.locked = True
        self._press_t0 = self.clock_ms()
        if self.on_start:
            await self.on_start()
        return "started"

    def reset(self) -> None:
        self.active = False
        self.locked = False
        self.stop_next = False


class EvdevHotkeyListener:
    """
    Optional Wayland + X11 global hold-to-talk listener using /dev/input/event*.
    Requires `evdev` Python package and read access to /dev/input/event* (input group).
    """

    def __init__(
        self,
        hold_keys: list[str],
        sm: TalkKeyStateMachine,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        self.hold_keys = set(hold_keys)
        self.sm = sm
        self.on_log = on_log
        self._tasks: list[asyncio.Task] = []
        self._down: set[str] = set()
        self._combo_active = False
        self._running = False

    def is_supported(self) -> bool:
        try:
            import evdev  # noqa: F401
            return any(p.exists() for p in Path("/dev/input").glob("event*"))
        except ImportError:
            return False

    async def start(self) -> bool:
        try:
            import evdev
        except ImportError:
            return False

        devices = []
        for path in sorted(Path("/dev/input").glob("event*")):
            try:
                dev = evdev.InputDevice(str(path))
                caps = dev.capabilities()
                if evdev.ecodes.EV_KEY in caps:
                    devices.append(dev)
            except Exception:
                continue

        if not devices:
            return False

        self._running = True
        for dev in devices:
            self._tasks.append(asyncio.create_task(self._watch_device(dev, evdev)))
        if self.on_log:
            self.on_log(f"evdev listener started on {len(devices)} input device(s)")
        return True

    async def _watch_device(self, dev, evdev) -> None:
        try:
            async for event in dev.async_read_loop():
                if not self._running:
                    break
                if event.type != evdev.ecodes.EV_KEY:
                    continue
                key_name = evdev.ecodes.KEY.get(event.code)
                if isinstance(key_name, list):
                    key_name = key_name[0]
                if not key_name or key_name not in self.hold_keys:
                    continue

                if event.value == 1:  # key down
                    self._down.add(key_name)
                elif event.value == 0:  # key up
                    self._down.discard(key_name)

                all_down = self.hold_keys.issubset(self._down)
                if all_down and not self._combo_active:
                    self._combo_active = True
                    await self.sm.press()
                elif not all_down and self._combo_active:
                    self._combo_active = False
                    await self.sm.release()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if self.on_log:
                self.on_log(f"evdev device {dev.path} closed: {exc}")
        finally:
            try:
                dev.close()
            except Exception:
                pass

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()
        self._down.clear()
        self._combo_active = False
