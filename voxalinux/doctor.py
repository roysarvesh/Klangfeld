"""Startup Readiness & Permission Doctor for Ubuntu 22.04+ (Wayland & X11)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .config import VoxaConfig, resolve_api_key
from .detector import Capabilities, detect_capabilities
from .engines import EngineManager


@dataclass
class CheckItem:
    id: str
    name: str
    status: str  # "pass" | "warn" | "fail"
    detail: str
    fix: str = ""


def run_doctor(
    cfg: VoxaConfig,
    caps: Capabilities | None = None,
    engines: EngineManager | None = None,
) -> dict[str, Any]:
    c = caps or detect_capabilities()
    eng = engines or EngineManager()
    checks: list[CheckItem] = []

    # 1. Session & Compositor
    if c.session_type in ("wayland", "x11"):
        checks.append(
            CheckItem(
                id="session",
                name="Display Session",
                status="pass",
                detail=f"{c.session_type} ({c.desktop} / {c.compositor})",
            )
        )
    else:
        checks.append(
            CheckItem(
                id="session",
                name="Display Session",
                status="warn",
                detail=f"Session '{c.session_type}' — headless or TTY; clipboard/paste may not work.",
                fix="Run inside a GNOME, KDE, Hyprland, Sway, or X11 desktop session.",
            )
        )

    # 2. Audio Capture
    if c.audio_recorders:
        checks.append(
            CheckItem(
                id="audio",
                name="Audio Capture",
                status="pass",
                detail=f"Backend: {c.audio_backend} (tools: {', '.join(c.audio_recorders)})",
            )
        )
    else:
        checks.append(
            CheckItem(
                id="audio",
                name="Audio Capture",
                status="fail",
                detail="No 16kHz PCM recorder found (pw-record, parec, or arecord).",
                fix="sudo apt install pipewire-bin pulseaudio-utils alsa-utils",
            )
        )

    # 3. Clipboard
    needed_clip = "wl-copy" if c.session_type == "wayland" else "xclip"
    if c.clipboards:
        checks.append(
            CheckItem(
                id="clipboard",
                name="Clipboard Tool",
                status="pass",
                detail=f"Available: {', '.join(c.clipboards)}",
            )
        )
    else:
        checks.append(
            CheckItem(
                id="clipboard",
                name="Clipboard Tool",
                status="fail",
                detail="No clipboard utility found.",
                fix=f"sudo apt install {'wl-clipboard' if needed_clip == 'wl-copy' else 'xclip'}",
            )
        )

    # 4. Text Injection
    if c.session_type == "wayland":
        if "wtype" in c.injectors or ("ydotool" in c.injectors and (c.ydotoold_running or c.uinput_writable)):
            checks.append(
                CheckItem(
                    id="injector",
                    name="Wayland Text Injection",
                    status="pass",
                    detail=f"Ready ({', '.join(c.injectors)})",
                )
            )
        elif "ydotool" in c.injectors:
            checks.append(
                CheckItem(
                    id="injector",
                    name="Wayland Text Injection",
                    status="warn",
                    detail="ydotool installed, but ydotoold is not running and /dev/uinput is not writable.",
                    fix="Install packaging/udev/99-voxa-uinput.rules, add user to 'input' group, or start ydotoold.",
                )
            )
        else:
            checks.append(
                CheckItem(
                    id="injector",
                    name="Wayland Text Injection",
                    status="warn",
                    detail="Neither wtype nor ydotool found; falling back to clipboard-only.",
                    fix="sudo apt install ydotool wtype  (wtype works on Sway/Hyprland; ydotool works on GNOME/KDE/all)",
                )
            )
    else:
        if "xdotool" in c.injectors:
            checks.append(
                CheckItem(
                    id="injector",
                    name="X11 Text Injection",
                    status="pass",
                    detail="xdotool available",
                )
            )
        else:
            checks.append(
                CheckItem(
                    id="injector",
                    name="X11 Text Injection",
                    status="warn",
                    detail="xdotool not found; falling back to clipboard-only.",
                    fix="sudo apt install xdotool xclip",
                )
            )

    # 5. Global Hotkeys / Hold-to-Talk
    if c.evdev_available:
        checks.append(
            CheckItem(
                id="hotkeys",
                name="Hold-to-Talk Hotkeys",
                status="pass",
                detail="evdev /dev/input/event* readable (supports hold-to-talk & double-tap lock)",
            )
        )
    elif c.portal_global_shortcuts:
        checks.append(
            CheckItem(
                id="hotkeys",
                name="Hold-to-Talk Hotkeys",
                status="pass",
                detail="xdg-desktop-portal GlobalShortcuts available",
            )
        )
    else:
        checks.append(
            CheckItem(
                id="hotkeys",
                name="Hold-to-Talk Hotkeys",
                status="warn",
                detail="/dev/input/event* not readable; use compositor shortcut -> `voxa-ctl toggle` or add user to input group.",
                fix="sudo usermod -aG input $USER  (then log out & back in) OR bind `voxa-ctl toggle` in your DE/WM shortcuts.",
            )
        )

    # 6. ASR & LLM Engines
    has_cloud = bool(resolve_api_key(cfg))
    has_local_asr = eng.local_asr_available(cfg)
    if has_cloud or has_local_asr:
        parts = []
        if has_cloud:
            parts.append("Cloud BYOK key configured")
        if has_local_asr:
            parts.append("Local whisper.cpp ready")
        if eng.local_llm_available(cfg):
            parts.append("Local LLM online")
        checks.append(
            CheckItem(
                id="engines",
                name="Transcription & Cleanup",
                status="pass",
                detail=" · ".join(parts),
            )
        )
    else:
        checks.append(
            CheckItem(
                id="engines",
                name="Transcription & Cleanup",
                status="fail",
                detail="No cloud API key (GROQ_API_KEY / VOXA_API_KEY) and no local whisper-cli model found.",
                fix="Set GROQ_API_KEY in Settings / env, or install whisper.cpp and place ggml-base.en.bin in ~/.local/share/voxa/models/",
            )
        )

    overall = "pass"
    if any(i.status == "fail" for i in checks):
        overall = "fail"
    elif any(i.status == "warn" for i in checks):
        overall = "warn"

    return {
        "overall": overall,
        "capabilities": c.to_dict(),
        "checks": [asdict(i) for i in checks],
    }
