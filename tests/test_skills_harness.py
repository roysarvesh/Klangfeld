import asyncio
from klangfeld.apps import InstalledApp
from klangfeld.config import KlangfeldConfig
from klangfeld.engines import EngineManager
from klangfeld.permissions import PermissionStore
from klangfeld.platform import LinuxAdapter
from klangfeld.skills_harness import SkillsHarness


def test_skills_harness_deterministic_and_offline_fallback(tmp_path):
    cfg = KlangfeldConfig()
    caps = LinuxAdapter().detect_capabilities(
        env={"XDG_SESSION_TYPE": "wayland", "HYPRLAND_INSTANCE_SIGNATURE": "1"},
        which_fn=lambda c: f"/usr/bin/{c}" if c in ("pw-record", "wl-copy", "wtype") else None,
    )
    apps = [
        InstalledApp(id="web.whatsapp", name="WhatsApp Web", exec_cmd=["https://web.whatsapp.com"], kind="web", aliases=["whatsapp"]),
        InstalledApp(id="firefox", name="Firefox", exec_cmd=["firefox"], kind="desktop", aliases=["firefox"]),
    ]
    perms = PermissionStore(perm_path=tmp_path / "perms.json", log_path=tmp_path / "log.json")
    perms.set_policy("web.whatsapp", "always_allow", "WhatsApp Web")

    # Engine with failing HTTP ping/post simulates offline LLM fallback
    offline_eng = EngineManager(
        http_post=lambda *a, **kw: (503, "offline"),
        http_ping=lambda *a, **kw: False,
    )

    out_md = tmp_path / "skills.md"
    harness = SkillsHarness(
        cfg=cfg,
        caps=caps,
        apps_provider=apps,
        permissions=perms,
        output_path=out_md,
        engines=offline_eng,
    )

    meta1 = asyncio.run(harness.generate(use_llm=True))
    assert meta1["wrote"] is True
    assert meta1["mode"] == "deterministic"
    text = out_md.read_text(encoding="utf-8")
    assert "# Klangfeld Active Skills & Capabilities" in text
    assert "### Always Allowed (1)" in text
    assert "WhatsApp Web" in text
    assert "### Ask Before Opening (1)" in text
    assert "Firefox" in text

    # Second run with unchanged state skips disk write
    meta2 = asyncio.run(harness.generate(use_llm=False))
    assert meta2["wrote"] is False


def test_skills_harness_debounced_refresh_on_change(tmp_path):
    cfg = KlangfeldConfig()
    caps = LinuxAdapter().detect_capabilities(env={"XDG_SESSION_TYPE": "x11"}, which_fn=lambda _: None)
    apps = [InstalledApp(id="web.whatsapp", name="WhatsApp Web", exec_cmd=["https://web.whatsapp.com"], kind="web")]
    perms = PermissionStore(perm_path=tmp_path / "perms.json", log_path=tmp_path / "log.json")
    out_md = tmp_path / "skills.md"

    events = []
    harness = SkillsHarness(
        cfg=cfg,
        caps=caps,
        apps_provider=apps,
        permissions=perms,
        output_path=out_md,
        on_updated=lambda m: events.append(m),
    )

    async def scenario():
        await harness.generate()
        assert len(events) == 1
        perms.set_policy("web.whatsapp", "deny", "WhatsApp Web")
        harness.schedule_refresh(delay_s=0.05)
        harness.schedule_refresh(delay_s=0.05)  # debounced to single run
        await asyncio.sleep(0.15)
        assert len(events) == 2
        assert "### Denied (1)" in out_md.read_text(encoding="utf-8")

    asyncio.run(scenario())
