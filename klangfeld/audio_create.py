"""Stage 3 Audio Creation: OS spoken TTS or pure-Python harmonic chime synthesis with progress frames."""

from __future__ import annotations

import asyncio
import math
import os
import shutil
import struct
import tempfile
from dataclasses import asdict, dataclass
from typing import Any, Awaitable, Callable

from .audio import SAMPLE_RATE, pcm_to_wav
from .config import current_os


@dataclass
class AudioCreationResult:
    ok: bool
    kind: str  # "tts" | "chime"
    backend: str
    duration_secs: float
    frames_emitted: int
    wav_bytes: bytes = b""
    error: str = ""

    def to_summary(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("wav_bytes", None)
        return d


def synthesize_harmonic_chime(
    duration_secs: float = 0.36,
    base_hz: float = 523.25,
    second_hz: float = 659.25,
    sample_rate: int = SAMPLE_RATE,
) -> bytes:
    """Generate a gentle two-note harmonic confirmation WAV (pure Python, zero deps)."""
    total_samples = max(1, int(sample_rate * duration_secs))
    half = total_samples // 2
    samples: list[int] = []
    for i in range(total_samples):
        t = i / float(sample_rate)
        freq = base_hz if i < half else second_hz
        local_i = i if i < half else (i - half)
        local_len = half if i < half else max(1, total_samples - half)
        env = math.sin(math.pi * (local_i / float(local_len))) ** 0.8
        val = (
            0.22 * env * math.sin(2.0 * math.pi * freq * t)
            + 0.08 * env * math.sin(2.0 * math.pi * (freq * 2.0) * t)
        )
        samples.append(max(-32768, min(32767, int(val * 32767))))
    pcm = struct.pack(f"<{len(samples)}h", *samples)
    return pcm_to_wav(pcm, sample_rate=sample_rate)


async def _default_runner(cmd: list[str], timeout: float = 15.0) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    return (
        proc.returncode or 0,
        out_b.decode("utf-8", errors="replace"),
        err_b.decode("utf-8", errors="replace"),
    )


class AudioCreator:
    """
    Creates spoken audio or confirmation audio cues while emitting live Stage 3
    motion frames (`on_frame({progress, amplitude, kind, text})`) for the UI.
    """

    def __init__(
        self,
        os_name: str | None = None,
        runner: Callable[..., Awaitable[tuple[int, str, str]]] | None = None,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> None:
        self.os_name = os_name or current_os()
        self.runner = runner or _default_runner
        self.which = which_fn or shutil.which

    def _tts_command(self, text: str, out_wav: str) -> tuple[list[str], str] | None:
        safe_text = text[:400].strip()
        if not safe_text:
            return None
        if self.os_name == "linux":
            if self.which("espeak-ng"):
                return ["espeak-ng", "-w", out_wav, safe_text], "espeak-ng"
            if self.which("espeak"):
                return ["espeak", "-w", out_wav, safe_text], "espeak"
        elif self.os_name == "macos":
            if self.which("say"):
                return ["say", "-o", out_wav, "--data-format=LEI16@16000", safe_text], "macos-say"
        elif self.os_name == "windows":
            if self.which("powershell"):
                escaped = safe_text.replace("'", "''")
                ps = (
                    "Add-Type -AssemblyName System.Speech; "
                    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                    f"$s.SetOutputToWaveFile('{out_wav}'); $s.Speak('{escaped}'); $s.Dispose()"
                )
                return ["powershell", "-NoProfile", "-Command", ps], "windows-sapi"
        return None

    def _playback_command(self, wav_path: str) -> list[str] | None:
        if self.os_name == "linux":
            for cmd in ("pw-play", "paplay", "aplay"):
                if self.which(cmd):
                    return [cmd, wav_path]
        elif self.os_name == "macos":
            if self.which("afplay"):
                return ["afplay", wav_path]
        elif self.os_name == "windows":
            if self.which("powershell"):
                return [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"(New-Object Media.SoundPlayer '{wav_path}').PlaySync()",
                ]
        return None

    async def create_audio(
        self,
        text: str = "",
        mode: str = "auto",  # "auto" | "tts" | "chime"
        play: bool = False,
        on_frame: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
        frame_count: int = 8,
    ) -> AudioCreationResult:
        wav_bytes = b""
        kind = "chime"
        backend = "harmonic-synth"
        duration = 0.36

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            wav_path = tf.name

        try:
            if mode in ("auto", "tts") and text.strip():
                tts_info = self._tts_command(text, wav_path)
                if tts_info:
                    cmd, tts_backend = tts_info
                    try:
                        rc, _, _ = await self.runner(cmd, 15.0)
                        if rc == 0 and os.path.exists(wav_path) and os.path.getsize(wav_path) > 44:
                            with open(wav_path, "rb") as f:
                                wav_bytes = f.read()
                            kind = "tts"
                            backend = tts_backend
                            duration = max(0.3, min(10.0, len(wav_bytes) / float(SAMPLE_RATE * 2)))
                    except Exception:
                        wav_bytes = b""

            if not wav_bytes:
                wav_bytes = synthesize_harmonic_chime(duration_secs=duration)
                with open(wav_path, "wb") as f:
                    f.write(wav_bytes)
                kind = "chime"
                backend = "harmonic-synth"

            # Emit smooth synthesis/playback progress frames for Stage 3 motion visualization
            frames = max(3, frame_count)
            step_sleep = min(0.04, duration / float(frames))
            for idx in range(frames):
                progress = (idx + 1) / float(frames)
                amp = math.sin(math.pi * progress) * (0.85 if kind == "tts" else 0.65)
                if on_frame:
                    res = on_frame(
                        {
                            "progress": round(progress, 3),
                            "amplitude": round(max(0.05, amp), 4),
                            "kind": kind,
                            "backend": backend,
                        }
                    )
                    if asyncio.iscoroutine(res):
                        await res
                await asyncio.sleep(step_sleep)

            if play:
                play_cmd = self._playback_command(wav_path)
                if play_cmd:
                    try:
                        await self.runner(play_cmd, 10.0)
                    except Exception:
                        pass

            return AudioCreationResult(
                ok=True,
                kind=kind,
                backend=backend,
                duration_secs=round(duration, 3),
                frames_emitted=frames,
                wav_bytes=wav_bytes,
            )
        finally:
            try:
                os.unlink(wav_path)
            except OSError:
                pass
