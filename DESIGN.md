# Klangfeld Design System (`DESIGN.md`)

> User-first design tokens, 3-stage audio motion language, and OS-adaptive UI rules for **Klangfeld**.

## 1. UX Principles & Copy Rules

1. **Show only what users need:** Primary navigation uses plain, action-oriented labels (**Dictate**, **App Permissions**, **Themes**, **History**, **Words & Snippets**, **Settings**).
2. **Progressive disclosure:** Engine URLs, local `whisper.cpp` commands, Readiness Doctor, and the automatic `skills.md` viewer live inside a collapsed **Advanced & Diagnostics** drawer in Settings.
3. **OS-adaptive controls:** Settings render only controls relevant to the active platform (`Linux` Wayland/X11 injector vs. `macOS` Accessibility vs. `Windows` logon task).
4. **Reduced motion & idle throttling:** `AudioMotionEngine` cancels `requestAnimationFrame` immediately in `Idle` and disables loops under `prefers-reduced-motion: reduce`.

## 2. Built-in & Downloadable Themes (`klangfeld/themes.py`)

Four built-in themes + curated downloadable catalog (`klangfeld/data/theme_catalog.json`), all sharing a unified schema (`tokens` + `motion`):

| Theme ID | Mode | Canvas | Surface | Accent |
|---|---|---|---|---|
| `midnight` (Default) | Dark | `#090a0f` | `#12141d` | `#ff2e93` |
| `daylight` | Light | `#f7f8fb` | `#ffffff` | `#db2777` |
| `slate` | Dark | `#0f172a` | `#1e293b` | `#38bdf8` |
| `high-contrast` | Dark | `#000000` | `#0a0a0a` | `#ffd60a` |

Downloadable catalog entries (`nord-aurora`, `warm-paper`, `forest-moss`) and user-imported `.json` bundles pass strict color sanitization (`validate_theme`) before persisting.

## 3. Three-Stage Audio Motion Graphs (`electron/motion.js`)

| Stage | Trigger State | Visual Form | Motion Token |
|---|---|---|---|
| **Stage 1: Recording** | `Recording` | 32-bar symmetric live mic waveform with peak-hold markers | `motion.recording` |
| **Stage 2: Preprocessing** | `Preprocessing`, `Transcribing`, `Cleaning` | Dual-layer signal-conditioning wave + VAD noise-gate sweep band | `motion.preprocessing` |
| **Stage 3: Audio Creation** | `AudioCreation` | Harmonic dual-ribbon synthesis wave + bottom progress bar | `motion.audio_creation` |
| **Idle** | `Idle`, `ActionPending`, `Error` | Calm static baseline (zero animation frames) | `motion.grid` |

## 4. Permission-Gated Voice Actions

Voice app commands (*"Open WhatsApp"*) never execute silently unless explicitly permitted:
- Inline **Permission Banner** offers **Allow Once**, **Always Allow**, or **Deny**.
- Central **App Permissions** tab displays per-app policies (`Ask Every Time` / `Always Allow` / `Deny`) and a live **Recent App Actions** log.
