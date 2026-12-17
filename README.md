# Klangfeld

**Voice dictation and permission-gated voice actions for Linux (Ubuntu 22.04+, Wayland & X11), macOS, and Windows.**

Hold your talk key, speak naturally, and let go—clean text lands right where your cursor is blinking, or say *"Open WhatsApp"* to launch an approved app with your explicit permission.

---

## Download Klangfeld

Choose the package for your operating system:

| Platform | Package | Latest Direct Download |
|---|---|---|
| **Linux (Ubuntu / Debian)** | `.deb` package (Wayland & X11) | [klangfeld-linux-all.deb](https://github.com/roysarvesh/voxa-linux/releases/latest/download/klangfeld-linux-all.deb) |
| **Linux (Portable)** | `AppImage` (`x86_64`) | [klangfeld-linux-x86_64.AppImage](https://github.com/roysarvesh/voxa-linux/releases/latest/download/klangfeld-linux-x86_64.AppImage) |
| **Windows (10 / 11)** | Portable `.zip` (`x64`) | [klangfeld-windows-x64.zip](https://github.com/roysarvesh/voxa-linux/releases/latest/download/klangfeld-windows-x64.zip) |
| **macOS (Apple Silicon)** | `.tar.gz` (`arm64`) | [klangfeld-macos-arm64.tar.gz](https://github.com/roysarvesh/voxa-linux/releases/latest/download/klangfeld-macos-arm64.tar.gz) |
| **macOS (Intel)** | `.tar.gz` (`x64`) | [klangfeld-macos-x64.tar.gz](https://github.com/roysarvesh/voxa-linux/releases/latest/download/klangfeld-macos-x64.tar.gz) |
| **Verification** | SHA-256 Checksums | [SHA256SUMS.txt](https://github.com/roysarvesh/voxa-linux/releases/latest/download/SHA256SUMS.txt) |

> **Pinned versions:** To download a specific version (such as `v3.0.0`), browse [GitHub Releases](https://github.com/roysarvesh/voxa-linux/releases) or replace `latest/download/<file>` with `download/v3.0.0/<versioned-file>`.

---

## Quick Start

### Linux (Ubuntu 22.04+, Wayland & X11)
```bash
# Install the .deb package (or install via pip from source)
sudo apt install ./klangfeld-linux-all.deb
sudo apt install -y pipewire-bin wl-clipboard xclip xdotool ydotool

# Check readiness & start the background service
klangfeld-ctl doctor
systemctl --user enable --now klangfeld-d
```

### macOS & Windows
- **macOS:** Extract the `.tar.gz`, move `Klangfeld.app` to `/Applications`, allow Accessibility under **System Settings → Privacy & Security → Accessibility**, and run `klangfeld-ctl doctor`.
- **Windows:** Extract `klangfeld-windows-x64.zip`, optionally run `install-task.ps1` for logon startup, and launch `klangfeld-d.bat`.

---

## What It Does

- **Push-to-Talk & Hands-Free Dictation:** Hold to speak, or double-tap to lock recording hands-free. Empty or silent recordings are automatically skipped during preprocessing.
- **3-Stage Audio Motion Visuals:** Distinct, reduced-motion-aware visual feedback for **Recording**, **Audio Preprocessing**, and **Audio Creation**.
- **Permission-Gated App Launching:** Say *"Open WhatsApp"* (or any installed app) and approve with **Allow Once**, **Always Allow**, or **Deny**—backed by a central **App Permissions** manager and action log.
- **Themes:** Switch between built-in **Midnight**, **Daylight**, **Slate**, and **High Contrast** themes, download curated themes, or import/export `.json` theme bundles.
- **Automatic `skills.md` Harness:** Automatically discovers installed apps, active snippets, and permissions into `skills.md` without manual editing.
- **Privacy & Offline Ready:** Works with your own Groq/OpenAI-compatible API key or offline local `whisper.cpp` + local LLM fallback. Keys stay strictly in your user config (`0600`) or environment variables.

---

## Architecture & Development

- [Design Tokens & Motion Language (`DESIGN.md`)](DESIGN.md)
- [Upstream Audit & Linux Architecture Mapping (`docs/ARCHITECTURE_AUDIT.md`)](docs/ARCHITECTURE_AUDIT.md)

```bash
pip install --user -e ".[dev]"
python3 -m pytest -v
```
