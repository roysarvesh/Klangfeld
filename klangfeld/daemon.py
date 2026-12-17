"""klangfeld-d — Cross-platform background dictation & voice-action daemon with state machine & IPC."""

from __future__ import annotations

import asyncio
import base64
import re
import signal
import time
from dataclasses import asdict
from typing import Any, Awaitable, Callable

from .apps import AppDiscovery, InstalledApp, launch_app, match_app, parse_app_intent
from .audio import AudioRecorder, preprocess_audio
from .audio_create import AudioCreator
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
from .permissions import PermissionStore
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
from .skills_harness import SkillsHarness
from .themes import ThemeManager

STATES = (
    "Idle",
    "Recording",
    "Preprocessing",
    "Transcribing",
    "Cleaning",
    "AudioCreation",
    "Injecting",
    "ActionPending",
    "Error",
)


class KlangfeldDaemon:
    """Core Klangfeld daemon orchestrating audio, preprocessing, AI harness, skills.md, apps, themes, and injection."""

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
        app_discovery: AppDiscovery | None = None,
        permissions: PermissionStore | None = None,
        skills_harness: SkillsHarness | None = None,
        themes: ThemeManager | None = None,
        audio_creator: AudioCreator | None = None,
        app_runner: Callable[[list[str]], Awaitable[tuple[bool, str]]] | None = None,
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

        self.app_discovery = app_discovery or AppDiscovery(os_name=self.caps.os_name)
        self.apps: list[InstalledApp] = []
        self.permissions = permissions or PermissionStore()
        self.themes = themes or ThemeManager(catalog_url=self.cfg.theme_catalog_url)
        self.audio_creator = audio_creator or AudioCreator(os_name=self.caps.os_name)
        self.app_runner = app_runner

        self.state: str = "Idle"
        self.last_error: str = ""
        self.last_output: str = ""
        self.last_profile: str = "Default"
        self.logs: list[str] = []

        self._recorder: AudioRecorder | None = None
        self._focused_at_start: FocusedApp = FocusedApp()
        self._hotkey_listener: EvdevHotkeyListener | None = None

        self.ipc = IPCServer(self.endpoint, self.handle_rpc)

        async def _on_skills_updated(meta: dict[str, Any]) -> None:
            await self.ipc.broadcast("skills_updated", meta)

        self.skills_harness = skills_harness or SkillsHarness(
            cfg=self.cfg,
            caps=self.caps,
            apps_provider=lambda: self.apps,
            permissions=self.permissions,
            engines=self.engines,
            on_updated=_on_skills_updated,
        )
        if skills_harness is not None and skills_harness.on_updated is None:
            skills_harness.on_updated = _on_skills_updated

        self.sm = TalkKeyStateMachine(
            hands_free=self.cfg.hands_free,
            double_tap_ms=self.cfg.double_tap_ms,
            on_start=self._on_talk_start,
            on_stop=self._on_talk_stop,
        )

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
        self.apps = self.app_discovery.discover()
        await self.skills_harness.generate()
        self._log(
            f"klangfeld-d started ({self.caps.os_name}/{self.caps.session_type}/{self.caps.desktop}, apps={len(self.apps)})"
        )
        if self.caps.os_name == "linux" and self.caps.evdev_available:
            self._hotkey_listener = EvdevHotkeyListener(self.cfg.hold_keys, self.sm, on_log=self._log)
            await self._hotkey_listener.start()

    async def stop(self) -> None:
        if self._hotkey_listener:
            await self._hotkey_listener.stop()
        if self._recorder:
            try:
                await self._recorder.stop_raw()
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
        if self.state not in ("Idle", "Error", "ActionPending"):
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
            raw_pcm = await rec.stop_raw()
            await self._handle_captured_pcm(raw_pcm, self._focused_at_start)
        except Exception as exc:
            await self._set_state("Error", str(exc))
            self._log(f"Pipeline error: {exc}")

    async def _handle_captured_pcm(self, raw_pcm: bytes, focused: FocusedApp) -> dict[str, Any]:
        await self._set_state("Preprocessing")
        prep = preprocess_audio(
            raw_pcm,
            rms_threshold=self.cfg.vad_rms_threshold,
            min_speech_sec=self.cfg.vad_min_speech_sec,
            vad_enabled=self.cfg.vad_enabled,
        )
        prep_meta = {
            "noise_floor": round(prep.noise_floor, 5),
            "rms_peak": round(prep.rms_peak, 5),
            "speech_secs": round(prep.speech_secs, 3),
            "duration_secs": round(prep.duration_secs, 3),
            "has_speech": prep.has_speech,
            "skipped_reason": prep.skipped_reason,
        }
        await self.ipc.broadcast("preprocess", prep_meta)

        if not prep.has_speech:
            self._log(f"Skipped silent/empty recording ({prep.skipped_reason})")
            await self._set_state("Idle", "No speech detected — skipped")
            return {"skipped": True, "reason": prep.skipped_reason, "preprocess": prep_meta}

        return await self._process_audio(prep.wav_bytes, prep.duration_secs, focused)

    async def _process_audio(self, wav_bytes: bytes, secs: float, focused: FocusedApp) -> dict[str, Any]:
        await self._set_state("Transcribing")
        asr_res = await self.engines.transcribe(wav_bytes, self.cfg)
        raw = asr_res.text.strip()
        if not raw:
            await self._set_state("Idle", "Heard nothing")
            return {"text": "", "injected": False}
        return await self._process_text(raw, secs, asr_res.backend, focused)

    async def _run_audio_creation(self, text: str = "", mode: str = "auto", play: bool = False) -> dict[str, Any]:
        await self._set_state("AudioCreation", text[:80])

        async def _emit(frame: dict[str, Any]) -> None:
            await self.ipc.broadcast("audio_creation", frame)

        res = await self.audio_creator.create_audio(text=text, mode=mode, play=play, on_frame=_emit)
        await self._set_state("Idle", self.last_output)
        return res.to_summary()

    async def _handle_app_action(self, app: InstalledApp, utterance: str) -> dict[str, Any]:
        policy = self.permissions.get_policy(app.id)
        if policy == "deny":
            self.permissions.record_action(
                app.id, app.name, utterance, decision="deny", status="denied"
            )
            msg = f"Blocked launching {app.name} (permission denied)"
            self._log(msg)
            await self._set_state("Idle", msg)
            return {"action": "denied", "app": app.to_dict(), "out": msg, "injected": False}

        if policy == "always_allow":
            ok, detail = await launch_app(app, os_name=self.caps.os_name, runner=self.app_runner)
            self.permissions.record_action(
                app.id,
                app.name,
                utterance,
                decision="always_allow",
                status="launched" if ok else "failed",
                error="" if ok else detail,
            )
            msg = f"Opened {app.name}" if ok else f"Failed to open {app.name}: {detail}"
            self.last_output = msg
            await self._set_state("Idle", msg)
            await self.ipc.broadcast("app_launched", {"app": app.to_dict(), "ok": ok, "detail": detail})
            return {"action": "launched" if ok else "error", "app": app.to_dict(), "out": msg, "detail": detail, "injected": False}

        # Policy == "ask": create pending permission prompt
        req = self.permissions.create_pending(app.id, app.name, utterance)
        await self._set_state("ActionPending", f"Permission needed to open {app.name}")
        await self.ipc.broadcast("permission_request", req.to_dict())
        return {
            "action": "permission_required",
            "app": app.to_dict(),
            "request": req.to_dict(),
            "out": f"Allow Klangfeld to open {app.name}?",
            "injected": False,
        }

    async def _process_text(
        self,
        raw: str,
        secs: float,
        backend: str,
        focused: FocusedApp,
        override_mode: str | None = None,
    ) -> dict[str, Any]:
        # Check for voice app-launch intent first (e.g. "open WhatsApp")
        if self.cfg.app_actions_enabled and override_mode is None:
            intent_query = parse_app_intent(raw, self.cfg.wake_word)
            if intent_query:
                if not self.apps:
                    self.apps = self.app_discovery.discover()
                matched = match_app(intent_query, self.apps)
                if matched:
                    return await self._handle_app_action(matched, raw)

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

        if self.cfg.spoken_feedback and out:
            await self._run_audio_creation(text=out, mode="auto", play=True)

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
            skills_info = self.skills_harness.read()
            skills_meta = {k: v for k, v in skills_info.items() if k != "content"}
            return {
                "state": self.state,
                "last_error": self.last_error,
                "last_output": self.last_output,
                "last_profile": self.last_profile,
                "capabilities": self.caps.to_dict(),
                "has_api_key": bool(resolve_api_key(self.cfg)),
                "stats": self.history.stats(),
                "harness": self.harness.telemetry.to_dict(),
                "theme": self.themes.get_theme(self.cfg.theme),
                "pending_permissions": self.permissions.list_pending(),
                "skills_meta": skills_meta,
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
                await self._recorder.stop_raw()
                self._recorder = None
            self.sm.reset()
            await self._set_state("Idle", "Cancelled")
            return {"cancelled": True}

        if method == "process_pcm":
            pcm_b = base64.b64decode(str(params.get("pcm_b64") or ""))
            focused = await self._detect_focused_app()
            return await self._handle_captured_pcm(pcm_b, focused)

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
            prev_theme = self.cfg.theme
            for k, v in params.items():
                if hasattr(self.cfg, k):
                    setattr(self.cfg, k, v)
            save_config(self.cfg)
            self.sm.hands_free = self.cfg.hands_free
            self.sm.double_tap_ms = self.cfg.double_tap_ms
            if self.cfg.theme != prev_theme:
                await self.ipc.broadcast("theme_changed", self.themes.get_theme(self.cfg.theme))
            self.skills_harness.schedule_refresh()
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

        # Apps & Permissions
        if method == "apps.list":
            if not self.apps:
                self.apps = self.app_discovery.discover()
            return [a.to_dict() | {"policy": self.permissions.get_policy(a.id)} for a in self.apps]

        if method == "apps.refresh":
            self.apps = self.app_discovery.discover()
            self.skills_harness.schedule_refresh()
            return [a.to_dict() | {"policy": self.permissions.get_policy(a.id)} for a in self.apps]

        if method == "apps.open":
            if not self.apps:
                self.apps = self.app_discovery.discover()
            app_id = str(params.get("app_id") or "")
            query = str(params.get("query") or "")
            utterance = str(params.get("utterance") or f"open {query or app_id}")
            app = next((a for a in self.apps if a.id == app_id), None) if app_id else match_app(query, self.apps)
            if not app:
                raise ValueError(f"App not found: {app_id or query}")
            return await self._handle_app_action(app, utterance)

        if method == "permissions.set":
            rec = self.permissions.set_policy(
                str(params["app_id"]),
                str(params["policy"]),
                str(params.get("app_name") or ""),
            )
            self.skills_harness.schedule_refresh()
            return rec

        if method == "permissions.respond":
            res = self.permissions.resolve_pending(
                str(params["request_id"]),
                str(params["decision"]),
                remember=bool(params.get("remember", False)),
            )
            req = res["request"]
            if res["approved"]:
                app = next((a for a in self.apps if a.id == req["app_id"]), None)
                if not app:
                    self.apps = self.app_discovery.discover()
                    app = next((a for a in self.apps if a.id == req["app_id"]), None)
                ok, detail = (
                    await launch_app(app, os_name=self.caps.os_name, runner=self.app_runner)
                    if app
                    else (False, "App no longer installed")
                )
                self.permissions.record_action(
                    req["app_id"],
                    req["app_name"],
                    req["utterance"],
                    decision=res["decision"],
                    status="launched" if ok else "failed",
                    error="" if ok else detail,
                )
                res["launched"] = ok
                res["launch_detail"] = detail
                msg = f"Opened {req['app_name']}" if ok else f"Failed to open {req['app_name']}: {detail}"
                self.last_output = msg
                await self._set_state("Idle", msg)
            else:
                self.permissions.record_action(
                    req["app_id"],
                    req["app_name"],
                    req["utterance"],
                    decision=res["decision"],
                    status="denied",
                )
                res["launched"] = False
                await self._set_state("Idle", f"Denied opening {req['app_name']}")

            if res["policy_changed"]:
                self.skills_harness.schedule_refresh()
            return res

        if method == "permissions.pending":
            return self.permissions.list_pending()

        if method == "permissions.log":
            return self.permissions.list_log(limit=int(params.get("limit", 50)))

        # Skills Harness
        if method in ("skills.get", "skills.export"):
            return self.skills_harness.read()

        if method == "skills.refresh":
            await self.skills_harness.generate(use_llm=params.get("use_llm"), force=True)
            return self.skills_harness.read()

        # Themes
        if method == "themes.list":
            return self.themes.list_themes()

        if method == "themes.get":
            return self.themes.get_theme(str(params.get("id") or self.cfg.theme))

        if method == "themes.apply":
            tid = str(params["id"])
            all_ids = {t["id"] for t in self.themes.list_themes()}
            if tid not in all_ids:
                raise ValueError(f"Theme '{tid}' not installed")
            self.cfg.theme = tid
            save_config(self.cfg)
            theme = self.themes.get_theme(tid)
            await self.ipc.broadcast("theme_changed", theme)
            return theme

        if method == "themes.catalog":
            return self.themes.fetch_catalog()

        if method == "themes.download":
            tid = str(params["id"])
            theme = self.themes.download_theme(tid)
            applied = False
            if params.get("apply", True):
                self.cfg.theme = theme["id"]
                save_config(self.cfg)
                applied = True
                await self.ipc.broadcast("theme_changed", theme)
            return {"theme": theme, "applied": applied}

        if method == "themes.import":
            payload = params.get("theme") if "theme" in params else params.get("json")
            theme = self.themes.import_theme(payload)
            if params.get("apply", False):
                self.cfg.theme = theme["id"]
                save_config(self.cfg)
                await self.ipc.broadcast("theme_changed", theme)
            return theme

        if method == "themes.export":
            tid = str(params.get("id") or self.cfg.theme)
            return {"id": tid, "json": self.themes.export_theme(tid)}

        if method == "themes.delete":
            tid = str(params["id"])
            deleted = self.themes.delete_theme(tid)
            if deleted and self.cfg.theme == tid:
                self.cfg.theme = "midnight"
                save_config(self.cfg)
                await self.ipc.broadcast("theme_changed", self.themes.get_theme("midnight"))
            return {"deleted": deleted}

        # Stage 3 Audio Creation
        if method == "audio.create":
            return await self._run_audio_creation(
                text=str(params.get("text") or ""),
                mode=str(params.get("mode") or "auto"),
                play=bool(params.get("play", False)),
            )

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
