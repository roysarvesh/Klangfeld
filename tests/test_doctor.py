from voxalinux.config import VoxaConfig
from voxalinux.detector import Capabilities
from voxalinux.doctor import run_doctor
from voxalinux.engines import EngineManager


def test_doctor_reports_pass_when_ready(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")
    caps = Capabilities(
        session_type="wayland",
        desktop="sway",
        compositor="Sway",
        audio_backend="pipewire",
        audio_recorders=["pw-record"],
        injectors=["wtype"],
        clipboards=["wl-copy"],
        evdev_available=True,
    )
    report = run_doctor(VoxaConfig(), caps=caps, engines=EngineManager(http_ping=lambda u, t: False))
    assert report["overall"] == "pass"
    assert all(c["status"] == "pass" for c in report["checks"])


def test_doctor_flags_missing_audio_and_keys(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("VOXA_API_KEY", raising=False)
    caps = Capabilities(
        session_type="x11",
        desktop="xfce",
        compositor="Xfwm4",
        audio_backend="none",
        audio_recorders=[],
        injectors=[],
        clipboards=[],
    )
    report = run_doctor(VoxaConfig(), caps=caps, engines=EngineManager(http_ping=lambda u, t: False))
    assert report["overall"] == "fail"
    failed_ids = {c["id"] for c in report["checks"] if c["status"] == "fail"}
    assert {"audio", "clipboard", "engines"}.issubset(failed_ids)
