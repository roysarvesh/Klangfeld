# Voxa Linux

**Voice dictation daemon & desktop utility for Ubuntu 22.04+ (Wayland & X11).**
Hold a key, speak, let go. Clean text lands at your cursor in any application.

> Expanded Linux port of [`bennettc1213/voxa`](https://github.com/bennettc1213/voxa) with decoupled `systemd --user` daemon (`voxad`), Wayland + X11 support, offline `whisper.cpp` + local LLM fallback, context-/app-aware profiles, encrypted/opt-in history with replay & undo, dynamic voice macros, and a built-in readiness doctor.

## Architecture

- **`voxad` (`systemd --user` daemon)**: State machine (`Idle` → `Recording` → `Transcribing` → `Cleaning` → `Injecting` / `Error`) serving NDJSON RPC & live events over `$XDG_RUNTIME_DIR/voxa/voxad.sock`.
- **`voxa-ctl` (CLI)**: Control recording (`press`, `release`, `toggle`), run diagnostics (`doctor`), search/replay history (`history`, `replay <id> --mode email`), undo last injection (`undo`), and store keys (`set-key`).
- **`electron/` (`Voxa Linux` UI)**: Studio talkback console, live waveform, system tray with close-to-tray, and tabs for History, Style, Dictionary, Snippets & Macros, App Profiles, Doctor, and Settings.

See [docs/ARCHITECTURE_AUDIT.md](docs/ARCHITECTURE_AUDIT.md) for the full reverse-engineering audit of upstream Voxa and Linux mapping.

## Quick Start (Ubuntu 22.04+)

```bash
# 1. Install system tools (pick Wayland/X11 tools for your session)
sudo apt update
sudo apt install -y python3 python3-pip pipewire-bin pulseaudio-utils wl-clipboard xclip xdotool ydotool

# 2. Install voxa-linux
pip install --user -e .

# 3. Run the Readiness Doctor
voxa-ctl doctor

# 4. Store your Groq / OpenAI-compatible API key securely (chmod 0600, or export GROQ_API_KEY)
voxa-ctl set-key "gsk_your_key_here"

# 5. Start the daemon
voxad
```

## Optional: `systemd --user` & `evdev` / `uinput`

```bash
mkdir -p ~/.config/systemd/user
cp packaging/systemd/voxad.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now voxad
```

To use `/dev/input/event*` hold-to-talk or `ydotool` without running as root, review `packaging/udev/99-voxa-uinput.rules` before installing:
```bash
sudo cp packaging/udev/99-voxa-uinput.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
sudo usermod -aG input "$USER"
```

Alternatively, bind `voxa-ctl toggle` (or `voxa-ctl press` / `voxa-ctl release`) directly in GNOME, KDE, Sway, or Hyprland keyboard shortcuts.

## Running Tests

```bash
python3 -m pytest -v
```
