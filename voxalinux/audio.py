"""16 kHz mono 16-bit PCM audio capture, mic enumeration, and VAD silence gating."""

from __future__ import annotations

import asyncio
import io
import math
import shutil
import struct
import subprocess
import wave
from dataclasses import dataclass
from typing import Callable


SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # 16-bit PCM


@dataclass
class AudioDevice:
    id: str
    name: str
    description: str
    backend: str


def list_microphones() -> list[AudioDevice]:
    """Enumerate input microphones via pactl (PipeWire-Pulse / PulseAudio)."""
    devices: list[AudioDevice] = []
    if shutil.which("pactl"):
        try:
            r = subprocess.run(
                ["pactl", "list", "sources"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if r.returncode == 0:
                cur: dict[str, str] = {}
                for line in r.stdout.splitlines():
                    s = line.strip()
                    if s.startswith("Source #"):
                        if cur.get("name") and ".monitor" not in cur["name"]:
                            devices.append(
                                AudioDevice(
                                    id=cur["name"],
                                    name=cur["name"],
                                    description=cur.get("desc", cur["name"]),
                                    backend="pulse",
                                )
                            )
                        cur = {}
                    elif s.startswith("Name:"):
                        cur["name"] = s.split(":", 1)[1].strip()
                    elif s.startswith("Description:"):
                        cur["desc"] = s.split(":", 1)[1].strip()
                if cur.get("name") and ".monitor" not in cur["name"]:
                    devices.append(
                        AudioDevice(
                            id=cur["name"],
                            name=cur["name"],
                            description=cur.get("desc", cur["name"]),
                            backend="pulse",
                        )
                    )
        except Exception:
            pass
    return devices


def compute_rms(pcm_bytes: bytes) -> float:
    """Compute normalized RMS amplitude [0.0, 1.0] for 16-bit signed LE PCM."""
    n = len(pcm_bytes) // 2
    if n == 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", pcm_bytes[: n * 2])
    sq = sum(s * s for s in samples)
    return math.sqrt(sq / n) / 32768.0


def apply_vad_gate(
    pcm_bytes: bytes,
    rms_threshold: float = 0.008,
    min_speech_sec: float = 0.25,
    frame_ms: int = 30,
    hangover_frames: int = 8,
) -> tuple[bytes, bool]:
    """
    Gate silence frames from 16kHz mono 16-bit PCM.
    Returns (filtered_pcm_bytes, has_speech).
    """
    bytes_per_frame = int(SAMPLE_RATE * SAMPLE_WIDTH * (frame_ms / 1000.0))
    if bytes_per_frame % 2 != 0:
        bytes_per_frame -= 1
    if len(pcm_bytes) < bytes_per_frame:
        rms = compute_rms(pcm_bytes)
        return (pcm_bytes, rms >= rms_threshold)

    out = bytearray()
    speech_frames = 0
    hang = 0
    pre_roll: bytes | None = None

    for offset in range(0, len(pcm_bytes), bytes_per_frame):
        chunk = pcm_bytes[offset : offset + bytes_per_frame]
        if len(chunk) < 2:
            continue
        rms = compute_rms(chunk)
        if rms >= rms_threshold:
            if hang == 0 and pre_roll is not None:
                out.extend(pre_roll)
            out.extend(chunk)
            speech_frames += 1
            hang = hangover_frames
        elif hang > 0:
            out.extend(chunk)
            hang -= 1
        else:
            pre_roll = chunk

    speech_sec = (speech_frames * frame_ms) / 1000.0
    has_speech = speech_sec >= min_speech_sec and len(out) > 0
    return bytes(out), has_speech


def pcm_to_wav(pcm_bytes: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Wrap raw 16-bit mono PCM into a standard RIFF WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def build_recorder_command(mic: str = "", which_fn: Callable[[str], str | None] = shutil.which) -> list[str]:
    """Select the best available 16kHz mono s16le stdout recorder command."""
    if which_fn("pw-record"):
        cmd = [
            "pw-record",
            "--rate",
            str(SAMPLE_RATE),
            "--channels",
            str(CHANNELS),
            "--format",
            "s16",
        ]
        if mic:
            cmd.extend(["--target", mic])
        cmd.append("-")
        return cmd

    if which_fn("parec"):
        cmd = [
            "parec",
            f"--rate={SAMPLE_RATE}",
            f"--channels={CHANNELS}",
            "--format=s16le",
            "--raw",
        ]
        if mic:
            cmd.append(f"--device={mic}")
        return cmd

    if which_fn("arecord"):
        cmd = [
            "arecord",
            "-q",
            "-f",
            "S16_LE",
            "-r",
            str(SAMPLE_RATE),
            "-c",
            str(CHANNELS),
            "-t",
            "raw",
        ]
        if mic and mic.startswith(("hw:", "plughw:", "default", "pulse")):
            cmd.extend(["-D", mic])
        cmd.append("-")
        return cmd

    raise RuntimeError("No audio recorder found (install pipewire-bin, pulseaudio-utils, or alsa-utils)")


class AudioRecorder:
    """Async streaming 16kHz mono PCM recorder with live RMS level callbacks."""

    def __init__(
        self,
        mic: str = "",
        on_level: Callable[[float], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.mic = mic
        self.on_level = on_level
        self.on_error = on_error
        self._proc: asyncio.subprocess.Process | None = None
        self._buf = bytearray()
        self._reader_task: asyncio.Task | None = None
        self._stopped = False

    async def start(self) -> None:
        cmd = build_recorder_command(self.mic)
        self._buf.clear()
        self._stopped = False
        self._proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._reader_task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        assert self._proc and self._proc.stdout
        try:
            while not self._stopped:
                chunk = await self._proc.stdout.read(1920)  # ~60ms at 16kHz s16le
                if not chunk:
                    break
                self._buf.extend(chunk)
                if self.on_level:
                    try:
                        self.on_level(compute_rms(chunk))
                    except Exception:
                        pass
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if self.on_error:
                self.on_error(str(exc))

    async def stop(
        self,
        vad_enabled: bool = True,
        vad_rms_threshold: float = 0.008,
        vad_min_speech_sec: float = 0.25,
    ) -> tuple[bytes, float, bool]:
        """Stop recording and return (wav_bytes, duration_secs, has_speech)."""
        self._stopped = True
        if self._proc:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                self._proc.kill()
            except ProcessLookupError:
                pass

        if self._reader_task:
            try:
                await asyncio.wait_for(self._reader_task, timeout=1.0)
            except Exception:
                self._reader_task.cancel()

        raw_pcm = bytes(self._buf)
        duration_secs = len(raw_pcm) / (SAMPLE_RATE * SAMPLE_WIDTH)
        if vad_enabled:
            filtered_pcm, has_speech = apply_vad_gate(
                raw_pcm,
                rms_threshold=vad_rms_threshold,
                min_speech_sec=vad_min_speech_sec,
            )
            wav_bytes = pcm_to_wav(filtered_pcm if has_speech else raw_pcm)
            return wav_bytes, duration_secs, has_speech

        return pcm_to_wav(raw_pcm), duration_secs, duration_secs >= 0.3
