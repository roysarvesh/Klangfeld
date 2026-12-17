"""klangfeld-d — Cross-platform background dictation daemon with state machine & IPC."""

from __future__ import annotations

import asyncio
import re
import signal
import time
from dataclasses import asdict
from typing import Any

from .audio import AudioRecorder
from .config import (
    KlangfeldConfig,
    ipc_endpoint,
    load_config,
    load_secrets,
    resolve_api_key,
    save_config,
    save_secrets,
)
from .doctor import run_doctor
from .engines import EngineManager
from .harness import TokenEfficientHarness
from .history import HistoryStore
from .hotkeys import EvdevHotkeyListener, TalkKeyStateMachine
from .injector import TextInjector
from .ipc import IPCServer
from .platform import FocusedApp, PlatformAdapter, PlatformCapabilities, get_adapter
from .processor import (
    apply_dictionary,
    apply_snippets,
    basic_cleanup,
    detect_command_mode,
    extract_voice_commands,
    fix_tokens,
    resolve_profile,
    word_count,
)

STATES = ("Idle", "Recording", "Transcribing", "Cleaning", "Injecting", "Error")


class KlangfeldDaemon:
    """Core Klangfeld daemon orchestrating audio, AI harness, profiles, history, and injection."""

    def __init__(
        self,
        endpoint: str | None = None,
        cfg: KlangfeldConfig | None = None,
        adapter: PlatformAdapter | None = None,
        caps: PlatformCapabilities | None = None,
        engines: EngineManager | None = None,
        injector: TextInjector | None = None,
        history: HistoryStore | None = None,
        harness: TokenEfficientHarness | None = None,
    ) -> None:
        self.endpoint = endpoint or ipc_endpoint()
        self.cfg = cfg or load_config()
        self.adapter = adapter or get_adapter()
        self.caps = caps or self.adapter.detect_capabilities()
        self.engines = engines or EngineManager()
        self.injector = injector or TextInjector(self.caps, adapter=self.adapter)
        self.history = history or HistoryStore(
            encrypt=self.cfg.history_encrypt,
            max_items=self.cfg.history_max_items,
        )
        self.harness = harness or TokenEfficientHarness()

        self.state: str = "Idle"
        self.last_error: str = ""
        self.last_output: str = ""
        self.last_profile: str = "Default"
        self.logs: list[str] = []

        self._recorder: AudioRecorder | None = None
        self._focused_at_start: FocusedApp = FocusedApp()
        self._hotkey_listener: EvdevHotkeyListener | None = None

        self.sm = TalkKeyStateMachine(
            hands_free=self.cfg.hands_free,
            double_tap_ms=self.cfg.double_tap_ms,
            on_start=self._on_talk_start,
            on_stop=self._on_talk_stop,
        )
        self.ipc = IPCServer(self.endpoint, self.handle_rpc)

    def _log(self, msg: str) -> None:
        self.logs.insert(0, f"{time.strftime('%H:%M:%S')}  {msg}")
        del self.logs[60:]

    async def _set_state(self, state: str, detail: str = "") -> None:
        if state not in STATES:
            raise ValueError(f"Invalid daemon state: {state}")
        self.state = state
        if state == "Error":
            self.last_error = detail
        await self.ipc.broadcast("state", {"state": state, "detail": detail})

    async def start(self) -> None:
        await self.ipc.start()
        self._log(
            f"klangfeld-d started ({self.caps.os_name}/{self.caps.session_type}/{self.caps.desktop})"
        )
        if self.caps.os_name == "linux" and self.caps.evdev_available:
            self._hotkey_listener = EvdevHotkeyListener(self.cfg.hold_keys, self.sm, on_log=self._log)
            await self._hotkey_listener.start()

    async def stop(self) -> None:
        if self._hotkey_listener:
            await self._hotkey_listener.stop()
        if self._recorder:
            try:
                await self._recorder.stop(vad_enabled=False)
            except Exception:
                pass
            self._recorder = None
        await self.ipc.stop()

    async def _detect_focused_app(self) -> FocusedApp:
        cmd = self.adapter.focused_app_cmd(self.caps)
        if not cmd:
            return FocusedApp()
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            out_b, _ = await asyncio.wait_for(proc.communicate(), timeout=2.0)
            if proc.returncode == 0:
                return self.adapter.parse_focused_app(self.caps, out_b.decode("utf-8", errors="replace"))
        except Exception:
            pass
        return FocusedApp()

    async def _on_talk_start(self) -> None:
        if self.state not in ("Idle", "Error"):
            return
        try:
            self._focused_at_start = await self._detect_focused_app()

            def _on_level(rms: float) -> None:
                asyncio.create_task(self.ipc.broadcast("level", {"rms": round(rms, 4)}))

            self._recorder = AudioRecorder(
                mic=self.cfg.mic,
                adapter=self.adapter,
                on_level=_on_level,
                on_error=lambda e: self._log(f"audio error: {e}"),
            )
            await self._recorder.start()
            await self._set_state("Recording", self._focused_at_start.app_id)
        except Exception as exc:
            self._recorder = None
            self.sm.reset()
            await self._set_state("Error", str(exc))
            self._log(f"Recording start failed: {exc}")

    async def _on_talk_stop(self) -> None:
        if self.state != "Recording" or not self._recorder:
            return
        rec = self._recorder
        self._recorder = None
        try:
            wav_bytes, secs, has_speech = await rec.stop(
                vad_enabled=self.cfg.vad_enabled,
                vad_rms_threshold=self.cfg.vad_rms_threshold,
                vad_min_speech_sec=self.cfg.vad_min_speech_sec,
            )
            if secs < 0.35 or not has_speech:
                await self._set_state("Idle", "No speech detected")
                return
            await self._process_audio(wav_bytes, secs, self._focused_at_start)
        except Exception as exc:
            await self._set_state("Error", str(exc))
            self._log(f"Pipeline error: {exc}")

    async def _process_audio(self, wav_bytes: bytes, secs: float, focused: FocusedApp) -> dict[str, Any]:
        await self._set_state("Transcribing")
        asr_res = await self.engines.transcribe(wav_bytes, self.cfg)
        raw = asr_res.text.strip()
        if not raw:
            await self._set_state("Idle", "Heard nothing")
            return {"text": "", "injected": False}
        return await self._process_text(raw, secs, asr_res.backend, focused)

    async def _process_text(
        self,
        raw: str,
        secs: float,
        backend: str,
        focused: FocusedApp,
        override_mode: str | None = None,
    ) -> dict[str, Any]:
        await self._set_state("Cleaning")
        profile = resolve_profile(self.cfg, focused)
        mode = override_mode or profile.mode
        self.last_profile = profile.profile_name

        cmd_instr = detect_command_mode(raw, self.cfg.wake_word)
        press_enter = False
        trail = ""

        if cmd_instr is not None:
            selection = await self.injector.grab_selection()
            msgs = self.harness.build_command_messages(
                cmd_instr, selection, max_selection_chars=self.cfg.max_selection_chars
            )
            res = await self.engines.chat_messages(msgs, self.cfg, smart=True)
            if not res:
                await self._set_state("Error", "Command Mode requires a cloud or local LLM")
                return {"text": "", "injected": False, "error": "No LLM available"}
            out = res.text
        else:
            s, press_enter = extract_voice_commands(raw)
            s = apply_dictionary(s, self.cfg.dictionary)
            s, snip_enter = apply_snippets(s, self.cfg.snippets, allow_shell=self.cfg.allow_shell_macros)
            press_enter = press_enter or snip_enter

            def _trail(m: re.Match[str]) -> str:
                nonlocal trail
                trail = "\n\n" if "NP" in m.group(0) else "\n"
                return ""

            s = re.sub(r"(\[\[N[PL]\]\]\s*)+$", _trail, s)

            if self.harness.should_bypass_llm(
                s, mode=mode, ai_clean=profile.ai_clean, bypass_max_words=self.cfg.bypass_llm_max_words
            ):
                self.harness.record_bypass(s)
                out = s if mode == "raw" else basic_cleanup(s)
            else:
                msgs = self.harness.build_cleanup_messages(self.cfg, s, mode)
                res = await self.engines.chat_messages(msgs, self.cfg, smart=(mode in ("email", "custom")))
                out = res.text if res else basic_cleanup(s)
                out = apply_dictionary(out, self.cfg.dictionary)

            out = fix_tokens(out) + trail

        self.last_output = out
        if self.cfg.history_enabled:
            self.history.add(
                raw=raw,
                out=out,
                mode=mode,
                backend=backend,
                app_id=focused.app_id,
                words=word_count(out),
                raw_words=word_count(raw),
                secs=secs,
                record_usage=(backend == "groq"),
            )

        injected = False
        method = "none"
        if profile.auto_paste:
            await self._set_state("Injecting")
            inj = await self.injector.inject(
                out,
                auto_paste=True,
                tier=self.cfg.injector_tier,
                paste_shortcut=profile.paste_shortcut,
                press_enter=press_enter,
            )
            injected = inj.ok
            method = inj.method

        if self.cfg.notify and injected:
            self.adapter.notify("Klangfeld", f"Pasted {word_count(out)} words ({profile.profile_name})")

        await self._set_state("Idle", out)
        await self.ipc.broadcast(
            "dictation",
            {
                "raw": raw,
                "out": out,
                "mode": mode,
                "profile": profile.profile_name,
                "backend": backend,
                "method": method,
                "injected": injected,
            },
        )
        return {
            "raw": raw,
            "out": out,
            "mode": mode,
            "profile": profile.profile_name,
            "backend": backend,
            "method": method,
            "injected": injected,
        }

    async def handle_rpc(self, method: str, params: dict[str, Any]) -> Any:
        if method == "status":
            return {
                "state": self.state,
                "last_error": self.last_error,
                "last_output": self.last_output,
                "last_profile": self.last_profile,
                "capabilities": self.caps.to_dict(),
                "has_api_key": bool(resolve_api_key(self.cfg)),
                "stats": self.history.stats(),
                "harness": self.harness.telemetry.to_dict(),
                "logs": self.logs[:30],
            }
        if method == "press":
            return {"action": await self.sm.press(), "state": self.state}
        if method == "release":
            return {"action": await self.sm.release(), "state": self.state}
        if method == "toggle":
            return {"action": await self.sm.toggle(), "state": self.state}
        if method == "cancel":
            if self._recorder:
                await self._recorder.stop(vad_enabled=False)
                self._recorder = None
            self.sm.reset()
            await self._set_state("Idle", "Cancelled")
            return {"cancelled": True}
        if method == "process_raw":
            focused = await self._detect_focused_app()
            return await self._process_text(
                str(params.get("raw") or ""),
                float(params.get("secs", 1.5)),
                "manual",
                focused,
                override_mode=params.get("mode"),
            )
        if method == "replay":
            entry = self.history.get(int(params["id"]))
            if not entry:
                raise ValueError(f"History entry {params['id']} not found")
            focused = await self._detect_focused_app()
            return await self._process_text(
                entry.raw, entry.secs, entry.backend, focused, override_mode=str(params.get("mode") or entry.mode)
            )
        if method == "undo":
            return asdict(await self.injector.undo_last_injection())
        if method == "history.list":
            return self.history.to_dicts(query=str(params.get("query") or ""), limit=int(params.get("limit", 100)))
        if method == "history.delete":
            return {"deleted": self.history.delete(int(params["id"]))}
        if method == "config.get":
            return asdict(self.cfg)
        if method == "config.set":
            for k, v in params.items():
                if hasattr(self.cfg, k):
                    setattr(self.cfg, k, v)
            save_config(self.cfg)
            self.sm.hands_free = self.cfg.hands_free
            self.sm.double_tap_ms = self.cfg.double_tap_ms
            return asdict(self.cfg)
        if method == "secrets.set":
            sec = load_secrets()
            for k, v in params.items():
                if v:
                    sec[str(k)] = str(v)
                else:
                    sec.pop(str(k), None)
            save_secrets(sec)
            return {"saved": True, "has_api_key": bool(resolve_api_key(self.cfg, sec))}
        if method == "mics":
            return self.adapter.list_microphones()
        if method == "doctor":
            return run_doctor(self.cfg, self.caps, self.adapter, self.engines)
        raise ValueError(f"Unknown RPC method: {method}")


async def run_daemon() -> None:
    daemon = KlangfeldDaemon()
    await daemon.start()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    await stop_event.wait()
    await daemon.stop()


def main() -> None:
    asyncio.run(run_daemon())


if __name__ == "__main__":
    main()
