from voxalinux.config import VoxaConfig
from voxalinux.focus import FocusedApp, resolve_profile
from voxalinux.history import HistoryStore


def test_encrypted_history_and_usage_stats(tmp_path):
    store = HistoryStore(
        db_path=tmp_path / "history.db",
        key_path=tmp_path / "history.key",
        encrypt=True,
    )
    eid = store.add(
        raw="um test dict",
        out="Test dict.",
        mode="clean",
        backend="groq",
        app_id="kitty",
        words=2,
        raw_words=3,
        secs=12.0,
    )
    entry = store.get(eid)
    assert entry is not None
    assert entry.out == "Test dict."
    assert entry.raw == "um test dict"

    # Verify raw DB row is encrypted
    with store._connect() as conn:
        raw_row = conn.execute("SELECT out FROM history WHERE id = ?", (eid,)).fetchone()
        assert raw_row["out"].startswith("enc:")

    st = store.stats()
    assert st["count"] == 1
    assert st["groq_hour_secs"] == 12.0


def test_app_aware_profile_resolution():
    cfg = VoxaConfig()
    term_prof = resolve_profile(cfg, FocusedApp(app_id="Alacritty", title="bash"))
    assert term_prof.mode == "developer"
    assert term_prof.paste_shortcut == "ctrl+shift+v"

    mail_prof = resolve_profile(cfg, FocusedApp(app_id="thunderbird", title="Compose"))
    assert mail_prof.mode == "email"
    assert mail_prof.paste_shortcut == "ctrl+v"
