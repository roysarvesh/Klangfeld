# Klangfeld

**Cross-platform voice dictation daemon & desktop console for Linux (Ubuntu 22.04+, Wayland & X11), macOS (Apple Silicon & Intel), and Windows (10/11).**
*(Originally started as `roysarvesh/voxa-linux`)*

Hold a key, speak, let go. Clean text lands at your cursor in any application.

## Architecture & Capabilities

- **`klangfeld-d` & `klangfeld-ctl`**: Background daemon (`Idle -> Recording -> Transcribing -> Cleaning -> Injecting / Error`) over local IPC (`$XDG_RUNTIME_DIR/klangfeld/klangfeld.sock` on Linux, Unix domain socket on macOS, Named Pipe `\\.\pipe\klangfeld-<user>` on Windows) streaming NDJSON RPC events.
- **Hybrid Speech & Text Pipeline**: Groq / OpenAI-compatible cloud endpoints with **offline `whisper.cpp` & local LLM fallback**, context- & app-aware profiles, style presets, custom dictionary, dynamic voice snippets/macros (`{{date}}`, `{{time}}`, `{{clipboard}}`, `{{env:VAR}}`), and opt-in encrypted SQLite history with replay & undo.
- **Token-Efficient AI Harnessing**: Routes short/clean dictations around LLM cleanup, compresses style/dictionary instructions into cached prefixes (`PromptPrefixCache`), bounds transcript/selection token budgets, and tracks tokens saved.
- **Desktop UI**: Electron Studio Talkback Console (`electron/`) following [DESIGN.md](DESIGN.md), with live waveform, close-to-tray, and tabs for Home, History, Style, Dictionary, Snippets & Macros, App Profiles, Doctor, and Settings.

## Quick Start

```bash
pip install --user -e .
klangfeld-ctl doctor
klangfeld-ctl set-key "gsk_your_key_here"
klangfeld-d
```

In another terminal (or bound to a global shortcut):
```bash
klangfeld-ctl toggle
```

## Platform Setup

- **Linux (Ubuntu 22.04+, Wayland & X11):** `packaging/systemd/klangfeld-d.service` (`systemctl --user enable --now klangfeld-d`) and optional `packaging/udev/99-voxa-uinput.rules`.
- **macOS (Apple Silicon & Intel):** `packaging/launchd/com.klangfeld.daemon.plist` (`launchctl load ~/Library/LaunchAgents/com.klangfeld.daemon.plist`) and grant Accessibility (`AXIsProcessTrusted`) in System Settings.
- **Windows (10/11):** `packaging/windows/install-task.ps1` for logon startup, WASAPI/DirectShow capture, Win32 `SendKeys`/`SendInput` paste, and Named Pipe IPC.

## Running Tests

```bash
python3 -m pytest -v
```
