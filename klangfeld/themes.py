"""Theme presets, schema validation, theme downloader, importer, and exporter."""

from __future__ import annotations

import copy
import json
import re
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .config import config_dir, ensure_secure_dir

REQUIRED_UI_TOKENS = (
    "bg_canvas",
    "bg_surface",
    "bg_elevated",
    "border_subtle",
    "ink_primary",
    "ink_muted",
    "accent",
    "accent_glow",
    "status_ok",
    "status_warn",
    "status_err",
)

REQUIRED_MOTION_TOKENS = (
    "recording",
    "preprocessing",
    "audio_creation",
    "grid",
    "glow",
)

THEME_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
RGB_COLOR_RE = re.compile(
    r"^rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\)$"
)


BUILTIN_THEMES: dict[str, dict[str, Any]] = {
    "midnight": {
        "id": "midnight",
        "name": "Midnight Studio",
        "version": "1.0.0",
        "mode": "dark",
        "author": "Klangfeld",
        "description": "Default studio dark theme with vibrant magenta signal accents.",
        "builtin": True,
        "tokens": {
            "bg_canvas": "#090a0f",
            "bg_surface": "#12141d",
            "bg_elevated": "#1a1d29",
            "border_subtle": "#262a38",
            "ink_primary": "#f4f6fb",
            "ink_muted": "#8e95a8",
            "accent": "#ff2e93",
            "accent_glow": "rgba(255, 46, 147, 0.24)",
            "status_ok": "#36d399",
            "status_warn": "#fbbd23",
            "status_err": "#ff6b8b",
        },
        "motion": {
            "recording": "#ff2e93",
            "preprocessing": "#fbbd23",
            "audio_creation": "#36d399",
            "grid": "rgba(244, 246, 251, 0.08)",
            "glow": "rgba(255, 46, 147, 0.28)",
        },
    },
    "daylight": {
        "id": "daylight",
        "name": "Daylight Clean",
        "version": "1.0.0",
        "mode": "light",
        "author": "Klangfeld",
        "description": "Bright crisp workspace with high readability for daytime work.",
        "builtin": True,
        "tokens": {
            "bg_canvas": "#f7f8fb",
            "bg_surface": "#ffffff",
            "bg_elevated": "#eef1f7",
            "border_subtle": "#d7dde9",
            "ink_primary": "#111827",
            "ink_muted": "#5c667a",
            "accent": "#db2777",
            "accent_glow": "rgba(219, 39, 119, 0.18)",
            "status_ok": "#059669",
            "status_warn": "#d97706",
            "status_err": "#dc2626",
        },
        "motion": {
            "recording": "#db2777",
            "preprocessing": "#d97706",
            "audio_creation": "#059669",
            "grid": "rgba(17, 24, 39, 0.08)",
            "glow": "rgba(219, 39, 119, 0.20)",
        },
    },
    "slate": {
        "id": "slate",
        "name": "Cool Slate",
        "version": "1.0.0",
        "mode": "dark",
        "author": "Klangfeld",
        "description": "Balanced graphite slate with electric cyan dictation meters.",
        "builtin": True,
        "tokens": {
            "bg_canvas": "#0f172a",
            "bg_surface": "#1e293b",
            "bg_elevated": "#273549",
            "border_subtle": "#334155",
            "ink_primary": "#f1f5f9",
            "ink_muted": "#94a3b8",
            "accent": "#38bdf8",
            "accent_glow": "rgba(56, 189, 248, 0.24)",
            "status_ok": "#34d399",
            "status_warn": "#fbbf24",
            "status_err": "#f87171",
        },
        "motion": {
            "recording": "#38bdf8",
            "preprocessing": "#fbbf24",
            "audio_creation": "#34d399",
            "grid": "rgba(241, 245, 249, 0.08)",
            "glow": "rgba(56, 189, 248, 0.26)",
        },
    },
    "high-contrast": {
        "id": "high-contrast",
        "name": "High Contrast",
        "version": "1.0.0",
        "mode": "dark",
        "author": "Klangfeld",
        "description": "Maximum contrast accessibility theme with crisp borders and amber/cyan bars.",
        "builtin": True,
        "tokens": {
            "bg_canvas": "#000000",
            "bg_surface": "#0a0a0a",
            "bg_elevated": "#181818",
            "border_subtle": "#ffffff",
            "ink_primary": "#ffffff",
            "ink_muted": "#d4d4d8",
            "accent": "#ffd60a",
            "accent_glow": "rgba(255, 214, 10, 0.30)",
            "status_ok": "#00f5a0",
            "status_warn": "#ffd60a",
            "status_err": "#ff4d6d",
        },
        "motion": {
            "recording": "#ffd60a",
            "preprocessing": "#00d9f5",
            "audio_creation": "#00f5a0",
            "grid": "rgba(255, 255, 255, 0.16)",
            "glow": "rgba(255, 214, 10, 0.32)",
        },
    },
    "axon": {
        "id": "axon",
        "name": "AXON Motion",
        "version": "1.0.0",
        "mode": "dark",
        "author": "AXON / Klangfeld",
        "description": "Pure black GPU studio theme with #aa88ff lavender highlights and monospace precision.",
        "builtin": True,
        "tokens": {
            "bg_canvas": "#000000",
            "bg_surface": "#0a0a0a",
            "bg_elevated": "#1c1c1c",
            "border_subtle": "#2a2a2a",
            "ink_primary": "#dddddd",
            "ink_muted": "#8a8a8a",
            "accent": "#aa88ff",
            "accent_glow": "rgba(170, 136, 255, 0.24)",
            "status_ok": "#36d399",
            "status_warn": "#fbbd23",
            "status_err": "#ff6b8b",
        },
        "motion": {
            "recording": "#aa88ff",
            "preprocessing": "#dddddd",
            "audio_creation": "#36d399",
            "grid": "rgba(221, 221, 221, 0.08)",
            "glow": "rgba(170, 136, 255, 0.28)",
        },
    },
}


def is_safe_color(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    s = val.strip()
    return bool(HEX_COLOR_RE.match(s) or RGB_COLOR_RE.match(s))


def validate_theme(data: Any) -> dict[str, Any]:
    """Strictly validate theme schema and sanitize every color token."""
    if not isinstance(data, dict):
        raise ValueError("Theme must be a JSON object")

    theme_id = str(data.get("id") or "").strip()
    if not THEME_ID_RE.match(theme_id):
        raise ValueError("Invalid theme 'id': use 2-41 lowercase alphanumeric, '-', or '_' characters")

    name = str(data.get("name") or "").strip()
    if not (1 <= len(name) <= 60):
        raise ValueError("Theme 'name' must be between 1 and 60 characters")

    mode = str(data.get("mode") or "dark").strip().lower()
    if mode not in ("dark", "light"):
        raise ValueError("Theme 'mode' must be 'dark' or 'light'")

    version = str(data.get("version") or "1.0.0").strip()[:24]
    tokens = data.get("tokens")
    motion = data.get("motion")
    if not isinstance(tokens, dict) or not isinstance(motion, dict):
        raise ValueError("Theme must include 'tokens' and 'motion' objects")

    clean_tokens: dict[str, str] = {}
    for k in REQUIRED_UI_TOKENS:
        if k not in tokens or not is_safe_color(tokens[k]):
            raise ValueError(f"Invalid or missing UI color token: '{k}'")
        clean_tokens[k] = str(tokens[k]).strip()

    clean_motion: dict[str, str] = {}
    for k in REQUIRED_MOTION_TOKENS:
        if k not in motion or not is_safe_color(motion[k]):
            raise ValueError(f"Invalid or missing motion color token: '{k}'")
        clean_motion[k] = str(motion[k]).strip()

    return {
        "id": theme_id,
        "name": name,
        "version": version,
        "mode": mode,
        "author": str(data.get("author") or "Custom").strip()[:60],
        "description": str(data.get("description") or "").strip()[:200],
        "builtin": False,
        "tokens": clean_tokens,
        "motion": clean_motion,
    }


def _default_http_get(url: str, timeout: float = 5.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Klangfeld/3.0"}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


class ThemeManager:
    """Manages built-in themes, custom theme installation, catalog downloads, import, and export."""

    def __init__(
        self,
        themes_dir: Path | None = None,
        catalog_url: str = "",
        bundled_catalog_path: Path | None = None,
        http_get: Callable[[str, float], str] | None = None,
    ) -> None:
        self.themes_dir = themes_dir or (config_dir() / "themes")
        self.catalog_url = catalog_url
        self.bundled_catalog_path = bundled_catalog_path or (
            Path(__file__).resolve().parent / "data" / "theme_catalog.json"
        )
        self.http_get = http_get or _default_http_get
        self._custom: dict[str, dict[str, Any]] = {}
        self._load_custom()

    def _load_custom(self) -> None:
        self._custom.clear()
        if not self.themes_dir.exists():
            return
        for p in sorted(self.themes_dir.glob("*.json")):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                clean = validate_theme(raw)
                if clean["id"] not in BUILTIN_THEMES:
                    self._custom[clean["id"]] = clean
            except Exception:
                continue

    def list_themes(self) -> list[dict[str, Any]]:
        out = [copy.deepcopy(t) for t in BUILTIN_THEMES.values()]
        for t in sorted(self._custom.values(), key=lambda x: x["name"].lower()):
            out.append(copy.deepcopy(t))
        return out

    def get_theme(self, theme_id: str) -> dict[str, Any]:
        if theme_id in BUILTIN_THEMES:
            return copy.deepcopy(BUILTIN_THEMES[theme_id])
        if theme_id in self._custom:
            return copy.deepcopy(self._custom[theme_id])
        return copy.deepcopy(BUILTIN_THEMES["midnight"])

    def fetch_catalog(self) -> dict[str, Any]:
        """Fetch curated theme catalog from remote URL, falling back gracefully to bundled catalog."""
        source = "remote"
        notice = ""
        raw_data: dict[str, Any] | None = None

        if self.catalog_url:
            try:
                text = self.http_get(self.catalog_url, 5.0)
                parsed = json.loads(text)
                if isinstance(parsed, dict) and isinstance(parsed.get("themes"), list):
                    raw_data = parsed
            except Exception as exc:
                notice = f"Online theme catalog unreachable ({exc}); showing curated offline catalog."
                raw_data = None

        if raw_data is None:
            source = "bundled-fallback"
            if not notice:
                notice = "Showing curated offline theme catalog."
            if self.bundled_catalog_path.exists():
                raw_data = json.loads(self.bundled_catalog_path.read_text(encoding="utf-8"))
            else:
                raw_data = {"themes": []}

        entries: list[dict[str, Any]] = []
        for item in raw_data.get("themes", []):
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id") or "")
            if not tid:
                continue
            entries.append(
                {
                    "id": tid,
                    "name": item.get("name", tid),
                    "version": item.get("version", "1.0.0"),
                    "mode": item.get("mode", "dark"),
                    "author": item.get("author", "Community"),
                    "description": item.get("description", ""),
                    "download_url": item.get("download_url", ""),
                    "installed": tid in self._custom or tid in BUILTIN_THEMES,
                    "theme": item.get("theme"),
                }
            )
        return {"source": source, "notice": notice, "themes": entries}

    def download_theme(self, theme_id: str) -> dict[str, Any]:
        catalog = self.fetch_catalog()
        match = next((t for t in catalog["themes"] if t["id"] == theme_id), None)
        if not match:
            raise ValueError(f"Theme '{theme_id}' not found in catalog")

        theme_obj = match.get("theme")
        if match.get("download_url"):
            try:
                raw_text = self.http_get(match["download_url"], 5.0)
                theme_obj = json.loads(raw_text)
            except Exception:
                if theme_obj is None:
                    raise

        if not theme_obj:
            raise ValueError(f"Catalog entry '{theme_id}' has no theme payload")
        return self.import_theme(theme_obj)

    def import_theme(self, raw_json_or_dict: str | dict[str, Any]) -> dict[str, Any]:
        if isinstance(raw_json_or_dict, str):
            try:
                data = json.loads(raw_json_or_dict)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON theme file: {exc}") from exc
        else:
            data = raw_json_or_dict

        clean = validate_theme(data)
        if clean["id"] in BUILTIN_THEMES:
            raise ValueError(f"Cannot overwrite built-in theme '{clean['id']}'")

        ensure_secure_dir(self.themes_dir)
        dest = self.themes_dir / f"{clean['id']}.json"
        dest.write_text(json.dumps(clean, indent=2), encoding="utf-8")
        self._custom[clean["id"]] = clean
        return copy.deepcopy(clean)

    def export_theme(self, theme_id: str) -> str:
        theme = self.get_theme(theme_id)
        export_obj = {k: v for k, v in theme.items() if k != "builtin"}
        return json.dumps(export_obj, indent=2)

    def delete_theme(self, theme_id: str) -> bool:
        if theme_id in BUILTIN_THEMES:
            raise ValueError("Cannot delete a built-in theme")
        dest = self.themes_dir / f"{theme_id}.json"
        existed = theme_id in self._custom or dest.exists()
        self._custom.pop(theme_id, None)
        if dest.exists():
            dest.unlink()
        return existed
