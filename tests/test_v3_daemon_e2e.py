import asyncio
import base64
import json
import struct

from klangfeld.apps import AppDiscovery
from klangfeld.audio import SAMPLE_RATE
from klangfeld.audio_create import AudioCreator
from klangfeld.config import KlangfeldConfig
from klangfeld.daemon import KlangfeldDaemon
from klangfeld.engines import EngineManager
from klangfeld.history import HistoryStore
from klangfeld.injector import TextInjector
from klangfeld.ipc import ipc_call
from klangfeld.permissions import PermissionStore
from klangfeld.platform import LinuxAdapter
from klangfeld.skills_harness import SkillsHarness
from klangfeld.themes import ThemeManager


def test_v3_daemon_full_vertical_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")
    sock = str(tmp_path / "klangfeld.sock")
    adp = LinuxAdapter()
    caps = adp.detect_capabilities(
        env={"XDG_SESSION_TYPE": "wayland", "HYPRLAND_INSTANCE_SIGNATURE": "1"},
        which_fn=lambda c: f"/usr/bin/{c}" if c in ("pw-record", "wl-copy", "wtype") else None,
    )

    launched_cmds = []

    async def fake_app_runner(argv):
        launched_cmds.append(argv)
        return True, "launched pid=999"

    async def fake_inj_runner(cmd, stdin_bytes=None, timeout=8.0):
        return 0, "", ""

    perms = PermissionStore(perm_path=tmp_path / "perms.json", log_path=tmp_path / "log.json")
    themes = ThemeManager(themes_dir=tmp_path / "themes", http_get=lambda u, t: (_ for _ in ()).throw(OSError("offline")))
    apps_disc = AppDiscovery(os_name="linux", desktop_dirs=[tmp_path / "empty_apps"], include_web_fallbacks=True)
    cfg = KlangfeldConfig(auto_paste=True)
    skills_path = tmp_path / "skills.md"
    skills = SkillsHarness(
        cfg=cfg,
        caps=caps,
        apps_provider=[],
        permissions=perms,
        output_path=skills_path,
    )

    daemon = KlangfeldDaemon(
        endpoint=sock,
        cfg=cfg,
        adapter=adp,
        caps=caps,
        engines=EngineManager(http_post=lambda u, d, h, t: (200, "{}")),
        injector=TextInjector(caps, adapter=adp, runner=fake_inj_runner),
        history=HistoryStore(db_path=tmp_path / "h.db"),
        app_discovery=apps_disc,
        permissions=perms,
        skills_harness=skills,
        themes=themes,
        audio_creator=AudioCreator(os_name="linux", which_fn=lambda _: None),
        app_runner=fake_app_runner,
    )
    # Wire live apps_provider
    skills._apps_provider = lambda: daemon.apps

    async def scenario():
        await daemon.start()
        try:
            # 1. skills.md generated automatically on startup
            assert skills_path.exists()
            assert "WhatsApp Web" in skills_path.read_text(encoding="utf-8")

            # 2. Silent PCM skipped cleanly during Stage 2 Preprocessing
            silent_pcm = struct.pack(f"<{int(SAMPLE_RATE * 0.5)}h", *([0] * int(SAMPLE_RATE * 0.5)))
            skip_res = await ipc_call(
                sock,
                "process_pcm",
                {"pcm_b64": base64.b64encode(silent_pcm).decode("ascii")},
            )
            assert skip_res["skipped"] is True
            assert skip_res["reason"] == "silence"

            # 3. "open WhatsApp" triggers Permission Gate (Allow Once)
            r_intent = await ipc_call(sock, "process_raw", {"raw": "open WhatsApp", "secs": 1.0})
            assert r_intent["action"] == "permission_required"
            req_id = r_intent["request"]["request_id"]

            r_allow = await ipc_call(
                sock,
                "permissions.respond",
                {"request_id": req_id, "decision": "allow_once"},
            )
            assert r_allow["approved"] is True
            assert r_allow["launched"] is True
            assert launched_cmds[-1] == ["xdg-open", "https://web.whatsapp.com"]

            # 4. Always Allow updates policy and triggers automatic skills.md refresh
            r_intent2 = await ipc_call(sock, "process_raw", {"raw": "open WhatsApp", "secs": 1.0})
            req_id2 = r_intent2["request"]["request_id"]
            await ipc_call(sock, "permissions.respond", {"request_id": req_id2, "decision": "always_allow"})
            await asyncio.sleep(0.55)
            assert "### Always Allowed (1)" in skills_path.read_text(encoding="utf-8")

            # 5. Theme download (offline fallback) + apply
            dl = await ipc_call(sock, "themes.download", {"id": "nord-aurora", "apply": True})
            assert dl["theme"]["id"] == "nord-aurora"
            assert dl["applied"] is True

            # 6. Stage 3 Audio Creation emits frames
            ac = await ipc_call(sock, "audio.create", {"text": "Ready", "play": False})
            assert ac["ok"] is True
            assert ac["frames_emitted"] >= 3
        finally:
            await daemon.stop()

    asyncio.run(scenario())
