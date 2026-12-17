"""XDG-compliant configuration and secure credential management for Voxa Linux."""

from __future__ import annotations

import json
import os
import stat
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def xdg_runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/voxa-runtime-{os.getuid()}")


def config_dir() -> Path:
    return xdg_config_home() / "voxa"


def data_dir() -> Path:
    return xdg_data_home() / "voxa"


def runtime_dir() -> Path:
    return xdg_runtime_dir() / "voxa"


def socket_path() -> Path:
    return Path(os.environ.get("VOXA_SOCKET") or (runtime_dir() / "voxad.sock"))


DEFAULT_STYLES: dict[str, str] = {
    "clean": (
        "Clean up this dictated text: remove filler words (um, uh, like, you know), "
        "false starts and repetitions, fix punctuation, capitalization and obvious mis-hearings. "
        "Keep the speaker's wording, tone and meaning. If the speaker corrects themselves "
        '("no wait, I mean…"), keep only the correction.'
    ),
    "email": (
        "Turn this dictated text into a polished, friendly, professional email body. "
        "Use short paragraphs. Keep every fact and request. Do not invent a subject, "
        "names or a signature that were not said."
    ),
    "chat": (
        "Turn this dictated text into a short, casual chat message for Slack or a text. "
        "Lowercase is fine, no greeting or sign-off, keep it brief and natural."
    ),
    "prompt": (
        "Turn this dictated text into a clear, well-structured prompt for an AI coding assistant. "
        "Keep every requirement, file name and technical term exactly. Use short paragraphs "
        "or a numbered list of steps where it helps. Do not add requirements that were not said."
    ),
    "notes": (
        'Turn this dictated text into concise bullet-point notes using "- " bullets. '
        "Keep every fact, number, name and action item."
    ),
    "developer": (
        "Format for a terminal, IDE, or code editor. Preserve exact technical identifiers, "
        "CLI flags, paths, and symbols. Do not add conversational filler or markdown fences "
        "unless dictated."
    ),
    "custom": "",
    "raw": "",
}


@dataclass
class AppProfile:
    name: str
    match_app: str  # regex matched against WM_CLASS / app_id / title
    mode: str = "clean"
    auto_paste: bool = True
    paste_shortcut: str = "auto"  # auto | ctrl+v | ctrl+shift+v | type
    ai_clean: bool = True


DEFAULT_PROFILES: list[dict[str, Any]] = [
    {
        "name": "Terminals",
        "match_app": r"(?i)(gnome-terminal|kitty|alacritty|wezterm|konsole|tilix|xfce4-terminal|terminator|foot|ghostty)",
        "mode": "developer",
        "auto_paste": True,
        "paste_shortcut": "ctrl+shift+v",
        "ai_clean": False,
    },
    {
        "name": "IDEs & Editors",
        "match_app": r"(?i)(code|vscode|codium|cursor|zed|neovim|nvim|jetbrains|pycharm|idea)",
        "mode": "prompt",
        "auto_paste": True,
        "paste_shortcut": "ctrl+v",
        "ai_clean": True,
    },
    {
        "name": "Email Clients",
        "match_app": r"(?i)(thunderbird|geary|evolution|mailspring)",
        "mode": "email",
        "auto_paste": True,
        "paste_shortcut": "ctrl+v",
        "ai_clean": True,
    },
    {
        "name": "Chat Apps",
        "match_app": r"(?i)(slack|discord|telegram|signal|element|mattermost)",
        "mode": "chat",
        "auto_paste": True,
        "paste_shortcut": "ctrl+v",
        "ai_clean": True,
    },
]


@dataclass
class VoxaConfig:
    # Engine & Endpoints: groq | openai | local | auto
    engine: str = "auto"
    cloud_base_url: str = "https://api.groq.com/openai/v1"
    asr_model: str = "whisper-large-v3-turbo"
    llm_model_fast: str = "openai/gpt-oss-20b"
    llm_model_smart: str = "openai/gpt-oss-120b"

    # Local offline fallback
    local_asr_cmd: str = 'whisper-cli -m "{model}" -f "{file}" -nt -np'
    local_asr_model: str = str(Path.home() / ".local/share/voxa/models/ggml-base.en.bin")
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
    swallow_keys: bool = False
    double_tap_ms: int = 500
    max_record_sec: int = 600

    # Processing & Injection
    mode: str = "clean"
    custom_style: str = "Write like a confident engineer: clear, concise, no fluff."
    wake_word: str = "Voxa"
    ai_clean: bool = True
    auto_paste: bool = True
    injector_tier: str = "auto"  # auto | wtype | ydotool | xdotool | clipboard
    notify: bool = False

    # Context-aware profiles & history
    app_profiles_enabled: bool = True
    profiles: list[dict[str, Any]] = field(default_factory=lambda: list(DEFAULT_PROFILES))
    history_enabled: bool = True
    history_encrypt: bool = False
    history_max_items: int = 500
    allow_shell_macros: bool = False

    # Dictionary & Snippets/Macros
    dictionary: list[dict[str, str]] = field(
        default_factory=lambda: [
            {"from": "claude code", "to": "Claude Code"},
            {"from": "n eight n", "to": "n8n"},
            {"from": "systemd", "to": "systemd"},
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


def load_config(path: Path | None = None) -> VoxaConfig:
    cfg_path = path or (config_dir() / "config.json")
    cfg = VoxaConfig()
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            for k, v in raw.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
        except Exception:
            pass
    return cfg


def save_config(cfg: VoxaConfig, path: Path | None = None) -> Path:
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

    # Environment variables always take precedence
    if os.environ.get("GROQ_API_KEY"):
        secrets["groq_api_key"] = os.environ["GROQ_API_KEY"]
    if os.environ.get("OPENAI_API_KEY"):
        secrets["openai_api_key"] = os.environ["OPENAI_API_KEY"]
    if os.environ.get("VOXA_API_KEY"):
        secrets["api_key"] = os.environ["VOXA_API_KEY"]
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


def resolve_api_key(cfg: VoxaConfig, secrets: dict[str, str] | None = None) -> str:
    sec = secrets if secrets is not None else load_secrets()
    if sec.get("api_key"):
        return sec["api_key"]
    if "groq.com" in cfg.cloud_base_url and sec.get("groq_api_key"):
        return sec["groq_api_key"]
    return sec.get("openai_api_key") or sec.get("groq_api_key") or ""
