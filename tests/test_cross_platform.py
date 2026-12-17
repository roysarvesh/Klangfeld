import asyncio
from klangfeld.config import KlangfeldConfig, ipc_endpoint
from klangfeld.doctor import run_doctor
from klangfeld.engines import EngineManager
from klangfeld.injector import TextInjector
from klangfeld.platform import LinuxAdapter, MacOSAdapter, WindowsAdapter


def test_cross_platform_ipc_endpoints(monkeypatch):
    monkeypatch.delenv("KLANGFELD_IPC", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    assert ipc_endpoint("linux") == "/run/user/1000/klangfeld/klangfeld.sock"
    assert ipc_endpoint("macos").endswith("klangfeld.sock")
    monkeypatch.setenv("USERNAME", "sarvesh")
    assert ipc_endpoint("windows") == r"\\.\pipe\klangfeld-sarvesh"


def test_macos_adapter_and_ax_doctor_check(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")
    adp = MacOSAdapter()
    caps = adp.detect_capabilities(which_fn=lambda c: f"/usr/bin/{c}" if c in ("sox", "pbcopy", "osascript") else None)
    assert caps.os_name == "macos"
    assert caps.audio_backend == "coreaudio"
    caps.accessibility_trusted = False
    doc = run_doctor(KlangfeldConfig(), caps=caps, adapter=adp, engines=EngineManager(http_ping=lambda u, t: False))
    assert doc["overall"] == "fail"
    assert any(c["id"] == "accessibility" and c["status"] == "fail" for c in doc["checks"])

    # Mocked macOS injection
    calls = []
    async def fake_run(cmd, stdin_bytes=None, timeout=8.0):
        calls.append((cmd, stdin_bytes))
        return 0, "", ""

    inj = TextInjector(caps, adapter=adp, runner=fake_run)
    res = asyncio.run(inj.inject("hello mac"))
    assert res.ok is True
    assert res.method == "cgevent-osascript-paste"
    assert calls[0][0] == ["pbcopy"]


def test_windows_adapter_and_sendinput_injection():
    adp = WindowsAdapter()
    caps = adp.detect_capabilities(which_fn=lambda c: f"C:\\bin\\{c}" if c in ("ffmpeg", "powershell") else None)
    assert caps.os_name == "windows"
    assert caps.audio_backend == "wasapi"
    assert adp.build_recorder_command(which_fn=lambda c: "ffmpeg" if c == "ffmpeg" else None)[0] == "ffmpeg"

    calls = []
    async def fake_run(cmd, stdin_bytes=None, timeout=8.0):
        calls.append((cmd, stdin_bytes))
        return 0, "", ""

    inj = TextInjector(caps, adapter=adp, runner=fake_run)
    res = asyncio.run(inj.inject("hello win"))
    assert res.ok is True
    assert res.method == "win32-sendinput-paste"
    assert "Set-Clipboard" in calls[0][0][-1]


def test_linux_adapter_wayland_and_x11():
    adp = LinuxAdapter()
    caps = adp.detect_capabilities(
        env={"XDG_SESSION_TYPE": "wayland", "HYPRLAND_INSTANCE_SIGNATURE": "xyz"},
        which_fn=lambda c: f"/usr/bin/{c}" if c in ("pw-record", "wl-copy", "wtype", "hyprctl") else None,
    )
    assert caps.session_type == "wayland"
    assert caps.desktop == "hyprland"
    assert caps.audio_backend == "pipewire"
