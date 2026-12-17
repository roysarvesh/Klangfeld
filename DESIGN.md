# Klangfeld Design System (`DESIGN.md`)

> Exported from `getdesign.ai` and refined in Figma for the **Klangfeld** cross-platform desktop console (Linux, macOS, Windows).

## 1. Design Tokens

### Color Palette (Dark Studio Theme)
| Token | Value | Usage |
|---|---|---|
| `--bg-canvas` | `#090A0F` | App background, main viewport |
| `--bg-surface` | `#12141D` | Sidebar, cards, input backgrounds |
| `--bg-elevated` | `#1A1D29` | Active nav item, hover states, modals |
| `--border-subtle` | `#262A38` | Card borders, dividers, input outlines |
| `--ink-primary` | `#F4F6FB` | Primary headings, body text |
| `--ink-muted` | `#8E95A8` | Secondary labels, metadata, hints |
| `--accent-signal` | `#FF2E93` | Studio talk button, active waveform, primary CTAs |
| `--accent-signal-glow` | `rgba(255, 46, 147, 0.24)` | Talk button halo, recording pulse |
| `--status-ok` | `#36D399` | Doctor PASS, daemon connected |
| `--status-warn` | `#FBBD23` | Doctor WARN, fallback active |
| `--status-err` | `#FF6B8B` | Doctor FAIL, daemon error state |

### Typography
- **UI Sans**: `"Inter", "Space Grotesk", system-ui, -apple-system, sans-serif`
- **Monospace**: `"JetBrains Mono", ui-monospace, SFMono-Regular, monospace`
- **Scale**:
  - Console State Heading: `28px` / `600` / `line-height: 1.15`
  - Page Heading (`h1`): `24px` / `600`
  - Section Heading (`h3`): `16px` / `600`
  - Body: `14px` / `400` / `line-height: 1.5`
  - Meta / Badges: `12px` / `500`

### Radii & Spacing
- `--radius-sm`: `8px` (inputs, buttons)
- `--radius-md`: `12px` (cards, list items)
- `--radius-lg`: `20px` (Studio Talkback Console)
- `--radius-pill`: `9999px` (mode chips, status badges, talk button)
- Grid unit: `4px` base (`12px`, `16px`, `24px`, `28px` rhythm).

## 2. Component Hierarchy

1. **AppShell** (`220px` fixed sidebar + fluid main stage)
   - **Sidebar**: Brand mark (`Klangfeld`), Navigation (`Home`, `History`, `Style`, `Dictionary`, `Snippets & Macros`, `App Profiles`, `Doctor`, `Settings`), Connection Footer (daemon status dot, OS/session badge).
   - **Tray**: Close-to-tray behavior across Linux/macOS/Windows with `Toggle Dictation`, `Undo Last Injection`, `Open Klangfeld`, `Quit`.
2. **TalkbackConsole** (Hero card on `Home`)
   - Circular `136px` **TalkButton** (`Idle` = signal magenta, `Recording` = inverted white with pulse ring).
   - **StateReadout** (`Idle`, `Recording`, `Transcribing`, `Cleaning`, `Injecting`, `Error`).
   - **LiveWaveform** (`Canvas` 32-bar RMS visualizer driven by `level` IPC events).
   - **ModeChips** (`clean`, `email`, `chat`, `prompt`, `notes`, `developer`, `custom`, `raw`).
   - **TokenTelemetryStrip** (shows LLM bypass rate & cached prefix hits alongside weekly words, WPM, time saved).
3. **DiagnosticCards** (`Doctor` tab)
   - Status badge (`PASS` / `WARN` / `FAIL`) + platform-specific remediation command (`systemd`/`uinput` on Linux, `AXIsProcessTrusted` on macOS, `SendInput`/WASAPI on Windows).
