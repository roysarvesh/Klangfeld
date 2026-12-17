from voxalinux.detector import (
    detect_audio_backend,
    detect_capabilities,
    detect_desktop,
    detect_session_type,
)


def test_detect_session_type_wayland_and_x11():
    assert detect_session_type({"XDG_SESSION_TYPE": "wayland"}) == "wayland"
    assert detect_session_type({"XDG_SESSION_TYPE": "x11"}) == "x11"
    assert detect_session_type({"WAYLAND_DISPLAY": "wayland-0"}) == "wayland"
    assert detect_session_type({"DISPLAY": ":0"}) == "x11"
    assert detect_session_type({}) == "unknown"


def test_detect_desktop_compositors():
    assert detect_desktop({"HYPRLAND_INSTANCE_SIGNATURE": "abc"}) == ("hyprland", "Hyprland")
    assert detect_desktop({"SWAYSOCK": "/run/user/1000/sway.sock"}) == ("sway", "Sway")
    assert detect_desktop({"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}) == ("gnome", "Mutter")
    assert detect_desktop({"XDG_CURRENT_DESKTOP": "KDE"}) == ("kde", "KWin")


def test_detect_audio_backend_priority():
    assert detect_audio_backend(lambda c: f"/usr/bin/{c}" if c in ("pw-record", "parec") else None) == (
        "pipewire",
        ["pw-record", "parec"],
    )
    assert detect_audio_backend(lambda c: "/usr/bin/parec" if c == "parec" else None) == (
        "pulseaudio",
        ["parec"],
    )
    assert detect_audio_backend(lambda c: "/usr/bin/arecord" if c == "arecord" else None) == (
        "alsa",
        ["arecord"],
    )


def test_detect_capabilities_mocked():
    tools = {"pw-record", "wl-copy", "wtype", "hyprctl", "whisper-cli", "notify-send"}
    caps = detect_capabilities(
        env={"XDG_SESSION_TYPE": "wayland", "HYPRLAND_INSTANCE_SIGNATURE": "1"},
        which_fn=lambda c: f"/usr/bin/{c}" if c in tools else None,
    )
    assert caps.session_type == "wayland"
    assert caps.desktop == "hyprland"
    assert caps.audio_backend == "pipewire"
    assert "wtype" in caps.injectors
    assert "wl-copy" in caps.clipboards
    assert caps.whisper_cli == "/usr/bin/whisper-cli"
    assert caps.notify_send is True
