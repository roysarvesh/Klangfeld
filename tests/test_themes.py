import json
import pytest

from klangfeld.themes import BUILTIN_THEMES, ThemeManager, validate_theme


def test_builtin_themes_valid():
    assert set(BUILTIN_THEMES.keys()) == {"midnight", "daylight", "slate", "high-contrast", "axon"}
    for tid, theme in BUILTIN_THEMES.items():
        # Validate copy passes schema checks
        copy_t = dict(theme)
        copy_t["id"] = f"custom-{tid}"
        cleaned = validate_theme(copy_t)
        assert cleaned["tokens"]["accent"] == theme["tokens"]["accent"]
        assert "recording" in cleaned["motion"]
        assert "preprocessing" in cleaned["motion"]
        assert "audio_creation" in cleaned["motion"]


def test_validate_theme_rejects_css_injection_and_missing_keys():
    bad = json.loads(json.dumps(BUILTIN_THEMES["midnight"]))
    bad["id"] = "bad-theme"
    bad["tokens"]["accent"] = "#fff; background: url(https://evil.test)"
    with pytest.raises(ValueError):
        validate_theme(bad)

    missing = {"id": "incomplete", "name": "Incomplete", "tokens": {}, "motion": {}}
    with pytest.raises(ValueError):
        validate_theme(missing)


def test_theme_catalog_offline_fallback_download_import_export(tmp_path):
    def failing_http(url, timeout):
        raise OSError("network disabled")

    mgr = ThemeManager(
        themes_dir=tmp_path / "themes",
        catalog_url="https://example.invalid/catalog.json",
        http_get=failing_http,
    )

    cat = mgr.fetch_catalog()
    assert cat["source"] == "bundled-fallback"
    assert len(cat["themes"]) >= 3

    dl = mgr.download_theme("nord-aurora")
    assert dl["id"] == "nord-aurora"
    assert (tmp_path / "themes" / "nord-aurora.json").exists()

    exported = mgr.export_theme("nord-aurora")
    parsed = json.loads(exported)
    parsed["id"] = "nord-custom"
    parsed["name"] = "Nord Custom"

    imported = mgr.import_theme(json.dumps(parsed))
    assert imported["id"] == "nord-custom"
    assert mgr.get_theme("nord-custom")["name"] == "Nord Custom"
    assert mgr.delete_theme("nord-custom") is True
