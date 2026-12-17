"""Cross-platform Startup Readiness & Permission Doctor (Linux, macOS, Windows)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .config import KlangfeldConfig, resolve_api_key
from .engines import EngineManager
from .platform import PlatformAdapter, PlatformCapabilities, get_adapter


@dataclass
class CheckItem:
    id: str
    name: str
    status: str  # "pass" | "warn" | "fail"
    detail: str
    fix: str = ""


def run_doctor(
    cfg: KlangfeldConfig,
    caps: PlatformCapabilities | None = None,
    adapter: PlatformAdapter | None = None,
    engines: EngineManager | None = None,
) -> dict[str, Any]:
    adp = adapter or get_adapter(caps.os_name if caps else None)
    c = caps or adp.detect_capabilities()
    eng = engines or EngineManager()
    checks: list[CheckItem] = []

    # 1. OS & Display Session
    checks.append(
        CheckItem(
            id="session",
            name="OS & Display Session",
            status="pass" if c.session_type != "unknown" else "warn",
            detail=f"{c.os_name} ({c.arch}) · {c.session_type} ({c.desktop} / {c.compositor})",
            fix="" if c.session_type != "unknown" else "Run inside a graphical desktop session.",
        )
    )

    # 2. Audio Capture
    if c.audio_recorders:
        checks.append(
            CheckItem(
                id="audio",
                name="Audio Capture",
                status="pass",
                detail=f"Backend: {c.audio_backend} ({', '.join(c.audio_recorders)})",
            )
        )
    else:
        fix = (
            "sudo apt install pipewire-bin pulseaudio-utils alsa-utils"
            if c.os_name == "linux"
            else "brew install sox ffmpeg"
            if c.os_name == "macos"
            else "Install ffmpeg for DirectShow/WASAPI capture"
        )
        checks.append(CheckItem(id="audio", name="Audio Capture", status="fail", detail="No 16kHz PCM recorder found.", fix=fix))

    # 3. Clipboard & Injection
    if c.clipboards or c.injectors:
        checks.append(
            CheckItem(
                id="injector",
                name="Clipboard & Text Injection",
                status="pass",
                detail=f"Clipboard: {', '.join(c.clipboards) or 'none'} · Injectors: {', '.join(c.injectors) or 'none'}",
            )
        )
    else:
        checks.append(
            CheckItem(
                id="injector",
                name="Clipboard & Text Injection",
                status="fail",
                detail="No clipboard or text-injection tools detected.",
                fix="sudo apt install wl-clipboard xclip xdotool ydotool" if c.os_name == "linux" else "Check OS tools",
            )
        )

    # 4. Platform-specific checks (evdev/uinput on Linux, AXIsProcessTrusted on macOS, WASAPI on Windows)
    for item in adp.doctor_platform_checks(c):
        checks.append(CheckItem(**item))

    # 5. ASR & LLM Engines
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
        checks.append(CheckItem(id="engines", name="Transcription & Cleanup", status="pass", detail=" · ".join(parts)))
    else:
        checks.append(
            CheckItem(
                id="engines",
                name="Transcription & Cleanup",
                status="fail",
                detail="No cloud API key (GROQ_API_KEY / KLANGFELD_API_KEY) and no local whisper-cli model found.",
                fix="Run `klangfeld-ctl set-key <key>` or place ggml-base.en.bin in ~/.local/share/klangfeld/models/",
            )
        )

    overall = "fail" if any(i.status == "fail" for i in checks) else ("warn" if any(i.status == "warn" for i in checks) else "pass")
    return {"overall": overall, "capabilities": c.to_dict(), "checks": [asdict(i) for i in checks]}
