import asyncio
from klangfeld.apps import AppDiscovery, launch_app, match_app, parse_app_intent
from klangfeld.permissions import PermissionStore


def test_linux_desktop_discovery_and_web_fallback(tmp_path):
    app_dir = tmp_path / "apps"
    app_dir.mkdir()
    (app_dir / "firefox.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Firefox Web Browser\nExec=/usr/bin/firefox %u\nGenericName=Web Browser\n",
        encoding="utf-8",
    )
    (app_dir / "hidden.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Hidden Tool\nExec=/usr/bin/true\nNoDisplay=true\n",
        encoding="utf-8",
    )

    disc = AppDiscovery(os_name="linux", desktop_dirs=[app_dir], include_web_fallbacks=True)
    apps = disc.discover()
    names = {a.name for a in apps}
    assert "Firefox Web Browser" in names
    assert "Hidden Tool" not in names
    assert "WhatsApp Web" in names

    ff = match_app("firefox", apps)
    assert ff is not None
    assert ff.exec_cmd == ["/usr/bin/firefox"]

    wa = match_app("whatsapp", apps)
    assert wa is not None
    assert wa.kind == "web"


def test_parse_app_intent_filters_ordinary_prose():
    assert parse_app_intent("open WhatsApp") == "WhatsApp"
    assert parse_app_intent("Hey Klangfeld, launch Firefox!") == "Firefox"
    assert parse_app_intent("switch to WhatsApp") == "WhatsApp"
    assert parse_app_intent("we should open a ticket tomorrow") is None
    assert parse_app_intent("open a window please") is None
    assert parse_app_intent("Hey Klangfeld, open a ticket") is None


def test_launch_app_uses_argv_no_shell(tmp_path):
    app_dir = tmp_path / "apps"
    app_dir.mkdir()
    (app_dir / "kitty.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Kitty\nExec=kitty --single-instance %U\n",
        encoding="utf-8",
    )
    apps = AppDiscovery(os_name="linux", desktop_dirs=[app_dir], include_web_fallbacks=True).discover()

    launched = []

    async def fake_runner(argv):
        launched.append(argv)
        return True, "ok"

    kitty = match_app("kitty", apps)
    wa = match_app("whatsapp", apps)
    assert kitty and wa

    ok1, _ = asyncio.run(launch_app(kitty, os_name="linux", runner=fake_runner))
    ok2, _ = asyncio.run(launch_app(wa, os_name="linux", runner=fake_runner))
    assert ok1 and ok2
    assert launched[0] == ["kitty", "--single-instance"]
    assert launched[1] == ["xdg-open", "https://web.whatsapp.com"]


def test_permission_store_allow_once_always_allow_and_deny(tmp_path):
    store = PermissionStore(perm_path=tmp_path / "perms.json", log_path=tmp_path / "log.json")
    assert store.get_policy("web.whatsapp") == "ask"

    # Allow Once leaves policy as 'ask'
    p1 = store.create_pending("web.whatsapp", "WhatsApp Web", "open WhatsApp")
    r1 = store.resolve_pending(p1.request_id, "allow_once")
    assert r1["approved"] is True
    assert r1["policy_changed"] is False
    assert store.get_policy("web.whatsapp") == "ask"

    # Always Allow persists policy
    p2 = store.create_pending("web.whatsapp", "WhatsApp Web", "open WhatsApp")
    r2 = store.resolve_pending(p2.request_id, "always_allow")
    assert r2["approved"] is True
    assert r2["policy_changed"] is True
    assert store.get_policy("web.whatsapp") == "always_allow"

    # Reload from disk and verify persistence + deny
    store2 = PermissionStore(perm_path=tmp_path / "perms.json", log_path=tmp_path / "log.json")
    assert store2.get_policy("web.whatsapp") == "always_allow"

    p3 = store2.create_pending("web.slack", "Slack Web", "open Slack")
    r3 = store2.resolve_pending(p3.request_id, "deny", remember=True)
    assert r3["approved"] is False
    assert store2.get_policy("web.slack") == "deny"

    store2.record_action("web.whatsapp", "WhatsApp Web", "open WhatsApp", "always_allow", "launched")
    assert len(store2.list_log()) == 1
