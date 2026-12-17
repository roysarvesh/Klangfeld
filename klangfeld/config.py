"""Cross-platform configuration, IPC path resolution, and secure credential storage for Klangfeld."""

from __future__ import annotations

import json
import os
import stat
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def current_os(platform_str: str | None = None) -> str:
    p = (platform_str or sys.platform).lower()
    if p.startswith("linux"):
        return "linux"
    if p == "darwin":
        return "macos"
    if p.startswith("win"):
        return "windows"
    return "linux"


def config_dir(os_name: str | None = None) -> Path:
    o = os_name or current_os()
    if o == "macos":
        return Path.home() / "Library" / "Application Support" / "klangfeld"
    if o == "windows":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(appdata) / "klangfeld"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "klangfeld"


def data_dir(os_name: str | None = None) -> Path:
    o = os_name or current_os()
    if o == "macos":
        return Path.home() / "Library" / "Application Support" / "klangfeld" / "data"
    if o == "windows":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "klangfeld"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "klangfeld"


def runtime_dir(os_name: str | None = None) -> Path:
    o = os_name or current_os()
    if o == "macos":
        tmp = os.environ.get("TMPDIR") or "/tmp"
        return Path(tmp) / f"klangfeld-{os.getuid() if hasattr(os, 'getuid') else 'user'}"
    if o == "windows":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "klangfeld" / "run"
    xdg = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/klangfeld-runtime-{os.getuid() if hasattr(os, 'getuid') else 0}")
    return xdg / "klangfeld"


def ipc_endpoint(os_name: str | None = None) -> str:
    """Return platform-appropriate IPC endpoint (Unix socket path or Windows Named Pipe)."""
    if os.environ.get("KLANGFELD_IPC"):
        return os.environ["KLANGFELD_IPC"]
    o = os_name or current_os()
    if o == "windows":
        user = os.environ.get("USERNAME") or "default"
        return rf"\\.\pipe\klangfeld-{user}"
    return str(runtime_dir(o) / "klangfeld.sock")


DEFAULT_STYLES: dict[str, str] = {
    "clean": (
        "Remove filler words, false starts, and repetitions. Fix punctuation and capitalization. "
        "Preserve speaker wording and tone."
    ),
    "email": (
        "Rewrite as a concise, professional email body in short paragraphs. Keep all facts and requests; "
        "do not invent subject, names, or signature."
    ),
    "chat": "Rewrite as a brief, casual Slack/text message. No greeting or sign-off.",
    "prompt": (
        "Structure as a clear prompt for an AI coding assistant. Preserve all file names, symbols, "
        "and requirements exactly."
    ),
    "notes": 'Format as concise "- " bullet-point notes preserving all facts and action items.',
    "developer": (
        "Format for terminal/IDE. Preserve exact CLI flags, paths, identifiers, and symbols; no markdown fences."
    ),
    "custom": "",
    "raw": "",
}


DEFAULT_PROFILES: list[dict[str, Any]] = [
    {
        "name": "Terminals",
        "match_app": r"(?i)(gnome-terminal|kitty|alacritty|wezterm|konsole|foot|ghostty|iterm2|terminal|windowsterminal|powershell|cmd)",
        "mode": "developer",
        "auto_paste": True,
        "paste_shortcut": "ctrl+shift+v",
        "ai_clean": False,
    },
    {
        "name": "IDEs & Editors",
        "match_app": r"(?i)(code|vscode|codium|cursor|zed|neovim|nvim|jetbrains|pycharm|idea|xcode)",
        "mode": "prompt",
        "auto_paste": True,
        "paste_shortcut": "ctrl+v",
        "ai_clean": True,
    },
    {
        "name": "Email Clients",
        "match_app": r"(?i)(thunderbird|geary|evolution|mailspring|mail|outlook)",
        "mode": "email",
        "auto_paste": True,
        "paste_shortcut": "ctrl+v",
        "ai_clean": True,
    },
    {
        "name": "Chat Apps",
        "match_app": r"(?i)(slack|discord|telegram|signal|element|mattermost|messages|teams)",
        "mode": "chat",
        "auto_paste": True,
        "paste_shortcut": "ctrl+v",
        "ai_clean": True,
    },
]


@dataclass
class KlangfeldConfig:
    # Engine & Endpoints: groq | openai | local | auto
    engine: str = "auto"
    cloud_base_url: str = "https://api.groq.com/openai/v1"
    asr_model: str = "whisper-large-v3-turbo"
    llm_model_fast: str = "openai/gpt-oss-20b"
    llm_model_smart: str = "openai/gpt-oss-120b"

    # Local offline fallback
    local_asr_cmd: str = 'whisper-cli -m "{model}" -f "{file}" -nt -np'
    local_asr_model: str = str(Path.home() / ".local/share/klangfeld/models/ggml-base.en.bin")
    local_llm_base_url: str = "http://127.0.0.1:11434/v1"
    local_llm_model: str = "llama3.2:3b"
    prefer_offline: bool = False

    # Language & Audio
    language: str = "en"
    mic: str = ""
    vad_enabled: bool = True
    vad_rms_threshold: float = 0.008
    vad_min_speech_sec: float = 0.25

    # Hotkeys & Behaviour
    hold_keys: list[str] = field(default_factory=lambda: ["KEY_LEFTCTRL", "KEY_LEFTALT"])
    hands_free: bool = True
    double_tap_ms: int = 500
    max_record_sec: int = 600

    # Processing, Token Harness & Injection
    mode: str = "clean"
    custom_style: str = "Write clearly and concisely with zero fluff."
    wake_word: str = "Klangfeld"
    ai_clean: bool = True
    auto_paste: bool = True
    injector_tier: str = "auto"
    notify: bool = False
    max_prompt_tokens: int = 600
    max_selection_chars: int = 2400
    bypass_llm_max_words: int = 7

    # Context-aware profiles, themes, skills & app actions
    theme: str = "midnight"
    theme_catalog_url: str = (
        "https://raw.githubusercontent.com/roysarvesh/voxa-linux/main/klangfeld/data/theme_catalog.json"
    )
    spoken_feedback: bool = False
    skills_auto_update: bool = True
    skills_use_llm: bool = False
    app_actions_enabled: bool = True
    app_profiles_enabled: bool = True
    profiles: list[dict[str, Any]] = field(default_factory=lambda: list(DEFAULT_PROFILES))
    history_enabled: bool = True
    history_encrypt: bool = False
    history_max_items: int = 500
    allow_shell_macros: bool = False

    # Dictionary & Snippets/Macros
    dictionary: list[dict[str, str]] = field(
        default_factory=lambda: [
            {"from": "klangfeld", "to": "Klangfeld"},
            {"from": "claude code", "to": "Claude Code"},
            {"from": "n eight n", "to": "n8n"},
        ]
    )
    snippets: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {
                "trigger": "my booking link",
                "text": "You can grab a time that works for you here: https://cal.com/your-link",
                "press_enter": False,
            },
            {
                "trigger": "today date",
                "text": "{{date}}",
                "press_enter": False,
            },
        ]
    )


def ensure_secure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, stat.S_IRWXU)
    except OSError:
        pass
    return path


def load_config(path: Path | None = None) -> KlangfeldConfig:
    cfg_path = path or (config_dir() / "config.json")
    cfg = KlangfeldConfig()
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            for k, v in raw.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
        except Exception:
            pass
    return cfg


def save_config(cfg: KlangfeldConfig, path: Path | None = None) -> Path:
    cfg_path = path or (config_dir() / "config.json")
    ensure_secure_dir(cfg_path.parent)
    cfg_path.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    return cfg_path


def load_secrets(path: Path | None = None) -> dict[str, str]:
    """Load API keys from environment variables first, then 0600 secrets.json."""
    secrets: dict[str, str] = {}
    sec_path = path or (config_dir() / "secrets.json")
    if sec_path.exists():
        try:
            data = json.loads(sec_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                secrets.update({str(k): str(v) for k, v in data.items() if v})
        except Exception:
            pass

    for env_k, sec_k in (
        ("GROQ_API_KEY", "groq_api_key"),
        ("OPENAI_API_KEY", "openai_api_key"),
        ("KLANGFELD_API_KEY", "api_key"),
        ("VOXA_API_KEY", "api_key"),
    ):
        if os.environ.get(env_k):
            secrets[sec_k] = os.environ[env_k]
    return secrets


def save_secrets(secrets: dict[str, str], path: Path | None = None) -> Path:
    sec_path = path or (config_dir() / "secrets.json")
    ensure_secure_dir(sec_path.parent)
    sec_path.write_text(json.dumps(secrets, indent=2), encoding="utf-8")
    try:
        os.chmod(sec_path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return sec_path


def resolve_api_key(cfg: KlangfeldConfig, secrets: dict[str, str] | None = None) -> str:
    sec = secrets if secrets is not None else load_secrets()
    if sec.get("api_key"):
        return sec["api_key"]
    if "groq.com" in cfg.cloud_base_url and sec.get("groq_api_key"):
        return sec["groq_api_key"]
    return sec.get("openai_api_key") or sec.get("groq_api_key") or ""
