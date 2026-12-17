import asyncio
from voxalinux.detector import Capabilities
from voxalinux.injector import TextInjector


def test_wayland_clipboard_and_wtype_paste():
    calls = []

    async def fake_run(cmd, stdin_bytes=None, timeout=8.0):
        calls.append((cmd, stdin_bytes))
        return 0, "", ""

    caps = Capabilities(
        session_type="wayland",
        desktop="hyprland",
        compositor="Hyprland",
        audio_backend="pipewire",
        injectors=["wtype"],
        clipboards=["wl-copy"],
    )
    inj = TextInjector(caps, runner=fake_run)
    res = asyncio.run(inj.inject("hello world", paste_shortcut="ctrl+shift+v", press_enter=True))
    assert res.ok is True
    assert res.method == "wtype-paste"
    assert calls[0][0] == ["wl-copy"]
    assert calls[0][1] == b"hello world"
    assert calls[1][0] == ["wtype", "-M", "ctrl", "-M", "shift", "-k", "v", "-m", "shift", "-m", "ctrl"]
    assert calls[2][0] == ["wtype", "-k", "Return"]


def test_x11_clipboard_and_xdotool_undo():
    calls = []

    async def fake_run(cmd, stdin_bytes=None, timeout=8.0):
        calls.append(cmd)
        return 0, "", ""

    caps = Capabilities(
        session_type="x11",
        desktop="gnome",
        compositor="Mutter",
        audio_backend="pulseaudio",
        injectors=["xdotool"],
        clipboards=["xclip"],
    )
    inj = TextInjector(caps, runner=fake_run)
    res = asyncio.run(inj.inject("test x11"))
    assert res.ok is True
    assert res.method == "xdotool-paste"
    undo = asyncio.run(inj.undo_last_injection())
    assert undo.ok is True
    assert undo.method == "xdotool-undo"
    assert ["xdotool", "key", "--clearmodifiers", "ctrl+z"] in calls
