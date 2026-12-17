# Voxa Reverse-Engineering Audit & Linux Architecture Mapping

## 1. Upstream Audit (`bennettc1213/voxa`)

All findings below are directly observed from inspecting `bennettc1213/voxa` (`package.json`, `main.js`, `preload.js`, `index.html`, `README.md`, `tray.png`, `build/`, `docs/`).

### 1.1 Repository Structure & Desktop Shell
- **Stack**: Single-window Electron app (`electron: ^33.0.0`, `electron-builder: ^25.1.8`) targeting Windows NSIS (`--win nsis --x64`).
- **Files**:
  - `package.json`: App ID `app.voxa.dictation`, version `1.1.0`, `main: "main.js"`.
  - `main.js` (59 lines): Single-instance lock (`app.requestSingleInstanceLock()`), creates `BrowserWindow` (1040×720, min 380×560, `autoHideMenuBar: true`, `contextIsolation: false`, `nodeIntegration: false`, `sandbox: false`). Implements **close-to-tray** (`win.on('close', e => { if (!quitting) { e.preventDefault(); win.hide(); } })`), system tray with `Open Voxa` and `Quit` menu items, and `app.on('window-all-closed', () => {})` to keep running in background.
  - `preload.js` (33 lines): Exposes `window.claude.use('desktop')` compatibility shim backed by `ipcMain.handle` channels: `fs.readFile`, `fs.writeFile`, `fs.stat`, `fs.mkdir`, `fs.rm`, `os.platform`, `os.homedir`, `shell.openPath`, `win.show`, `exec`, `spawn`, `proc.write`, `proc.kill`.
  - `index.html` (745 lines): Monolithic SPA containing all CSS, HTML views (`Home`, `Features`, `History`, `Style`, `Dictionary`, `Snippets`, `Settings`), audio recording, PowerShell script generation, Groq API calls, text processing, and tray/hotkey wiring.

### 1.2 Talk-Key Workflow (Windows)
- **Key Capture UI** (`#keyCap` in `index.html`): Captures up to 3 `KeyboardEvent.code` values, maps them to Windows Virtual-Key (`VK_*`) codes via `vkOf()`.
- **Global Keyboard Hook (`HOLD_PS`)**: Embedded PowerShell + inline C# (`KH` class) calling `SetWindowsHookEx(WH_KEYBOARD_LL = 13, ...)`.
  - **Key Swallowing**: When all configured `holdKeys` are pressed, non-modifier keys are swallowed (`return (IntPtr)1`) so they don't type into the active app.
  - **Hold-to-talk**: Transitions `idle` → `rec` on `DOWN`, writes `state.flag = 'rec'`, starts `winmm.dll` MCI `waveaudio` recording at `16000 Hz, 16-bit, mono`.
  - **Hands-free Double-Tap Lock**: If `Lock == '1'` and key is held `< 300 ms` twice within `< 700 ms`, `locked = true`; next tap stops recording. Includes a 2,500 ms `IdleMs()` watchdog and 600 s max recording cap.
  - **Release-to-inject**: On release, stops MCI recording, saves WAV (`hold.wav`), prints `SAVED`, re-warms MCI alias, and triggers `holdProcess(out)` in JS.

### 1.3 Audio Capture & Floating Overlay
- **Primary**: `winmm.dll` `mciSendString` (`open new type waveaudio`, `16000 Hz`, `16-bit`, `1 channel`, `32000 B/s`).
- **Fallback**: Browser `navigator.mediaDevices.getUserMedia` + `ScriptProcessorNode` downsampled to 16 kHz mono WAV (`toWav()`).
- **Floating Pill Overlay (`OVERLAY_PS`)**: PowerShell WinForms borderless topmost non-activating window (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT`), polling `state.flag` every 33 ms and reading peak levels via COM `MMDeviceEnumerator` / `IAudioMeterInformation`.

### 1.4 Transcription & Text Processing Pipeline
- **Engines**:
  - `groq`: `curl` POST to `https://api.groq.com/openai/v1/audio/transcriptions` with `model=whisper-large-v3-turbo`, `response_format=text`, optional `language`, and `prompt` seeded from custom dictionary terms.
  - `local`: Executes `localCmd` template (`{file}` replaced with WAV path), strips `[HH:MM:SS.mmm --> ...]` timestamps.
  - `builtin`: Claude desktop `dictation` API (unavailable outside Claude Desktop).
- **Voice Commands (`voiceCmds()`)**:
  - Trailing `press enter` / `hit enter` → sets `enter = true` flag (sends `K:enter` after paste).
  - `new paragraph` → `[[NP]]`, `new line` / `next line` → `[[NL]]`.
- **Dictionary & Snippets**:
  - `applyDict()`: Word-boundary case-insensitive regex replacement.
  - `applySnips()`: Trigger phrase regex replacement with full expansion text.
- **Auto Clean-up & Backtrack & Smart Lists**:
  - Short/simple `clean` mode (`words < 7` and no `NEEDAI` trigger like `actually`, `i mean`, `no wait`, `scratch that`, `rather`, `one...two`, `first...second`) uses regex `basic()` (strips filler words `um`, `uh`, `erm`, `you know`, `i mean`, `sort of`, `kind of`, fixes spacing, capitalizes, adds period).
  - Otherwise calls Groq Chat Completions (`openai/gpt-oss-20b` for standard, `openai/gpt-oss-120b` for `email`/`custom`/Command Mode) with style prompt, dictionary terms, and `SMART` instructions (self-correction & numbered list formatting).
- **Command Mode**:
  - Triggered when transcript starts with `^(hey|ok|okay)[,]?\s+<wake>\b` (default wake: `Voxa`).
  - `grabSelection()` clears clipboard, sends `Ctrl+C`, waits 180 ms, reads clipboard. Sends instruction + selection (or instruction alone) to `openai/gpt-oss-120b` and pastes the result.
- **Usage Tracking**: Tracks rolling 1-hour (7,200 s) and 24-hour (28,800 s) Groq audio seconds in `voxa-data.json`, plus weekly words, WPM, and time saved (assuming 40 WPM typing baseline).

### 1.5 Text Injection & Windows Assumptions to Replace
- **Windows-only assumptions in upstream**:
  1. `winmm.dll` MCI (`mciSendString`, `waveInGetNumDevs`, `waveInGetDevCaps`) for audio recording and mic enumeration.
  2. `user32.dll` `SetWindowsHookEx(WH_KEYBOARD_LL)` and `GetAsyncKeyState` for global hold-to-talk and key swallowing.
  3. `System.Windows.Forms.Clipboard` + `keybd_event(VK_CONTROL, 'V')` / `SendKeys.SendWait('^v')` for paste and `grabSelection()`.
  4. `MMDeviceEnumerator` COM API and WinForms `Pill` for floating mic meter overlay.
  5. `powershell.exe` spawned from Electron renderer (`contextIsolation: false` + `exec`/`spawn` IPC).
  6. Plaintext `voxa-data.json` containing `groqKey` in `~/.voxa/`.

---

## 2. Linux Architecture Mapping (`voxa-linux`, Ubuntu 22.04+ Wayland & X11)

| Voxa Capability | Windows Upstream | Linux Port (`voxa-linux`) |
|---|---|---|
| **Process Architecture** | Single Electron process + PowerShell child scripts | Split: `systemd --user` daemon (`voxad`) over Unix socket (`$XDG_RUNTIME_DIR/voxa/voxad.sock`) + Electron/GTK/CLI clients (`voxa-ui`, `voxa-ctl`) |
| **Audio Capture (16kHz PCM)** | `winmm.dll` MCI / WebAudio fallback | PipeWire (`pw-record`) → PulseAudio (`parec`) → ALSA (`arecord`) with RMS VAD silence gating & hot-plug recovery |
| **Mic Picker** | `waveInGetDevCaps` | `pactl list sources` / `wpctl` device enumeration |
| **Global Hotkey / Hold-to-Talk** | `SetWindowsHookEx(WH_KEYBOARD_LL)` | Multi-tier: `evdev` (`/dev/input/event*` for Wayland+X11 hold/double-tap), `xdg-desktop-portal` `GlobalShortcuts`, X11 `XGrabKey`/XTest, + compositor IPC (`voxa-ctl press/release/toggle`) |
| **Text Injection** | `Clipboard.SetText` + `keybd_event('^v')` | Multi-tier: `wtype` / `ydotool` / `xdotool` direct or clipboard (`wl-copy` / `xclip` / `xsel`) + `Ctrl+V` / `Ctrl+Shift+V` (terminals) + clipboard-only fallback |
| **Selection Grab (Command Mode)** | `SendKeys('^c')` + `Get-Clipboard` | `wl-paste --primary` (Wayland primary selection) / `xclip -o -selection primary` or simulated `Ctrl+C` + clipboard read |
| **ASR & LLM Cleanup** | Groq Cloud + `localCmd` | Groq + OpenAI-compatible BYOK + `whisper.cpp` local ASR + local LLM (`ollama`/`llama-server`) automatic/manual fallback |
| **App-Aware Profiles** | *Not in upstream* | Active window detection (`hyprctl`, `swaymsg`, `xdotool`, `kdotool`, GNOME Shell) → auto-switch Style & paste shortcut |
| **History & Undo** | Plaintext JSON array | Opt-in encrypted/local SQLite DB + Replay in any Style + Undo Last Injection |
| **Macros & Templates** | Static string snippets | Dynamic `{{date}}`, `{{time}}`, `{{clipboard}}`, `{{shell:...}}` & multi-step macros |
| **Diagnostics** | Basic `permBtn` | `voxa-ctl doctor` & UI Doctor tab checking session, audio, injection tools, uinput/input perms, and API/model health |
