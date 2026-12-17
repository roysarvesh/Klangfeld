"""Cross-platform 16 kHz mono 16-bit PCM audio capture & RMS VAD silence gating."""

from __future__ import annotations

import asyncio
import io
import math
import struct
import wave
from typing import Callable

from .platform import PlatformAdapter, get_adapter

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2


def compute_rms(pcm_bytes: bytes) -> float:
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
    bytes_per_frame = int(SAMPLE_RATE * SAMPLE_WIDTH * (frame_ms / 1000.0))
    if bytes_per_frame % 2 != 0:
        bytes_per_frame -= 1
    if len(pcm_bytes) < bytes_per_frame:
        return pcm_bytes, compute_rms(pcm_bytes) >= rms_threshold

    out = bytearray()
    speech_frames = 0
    hang = 0
    pre_roll: bytes | None = None

    for offset in range(0, len(pcm_bytes), bytes_per_frame):
        chunk = pcm_bytes[offset : offset + bytes_per_frame]
        if len(chunk) < 2:
            continue
        if compute_rms(chunk) >= rms_threshold:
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
    return bytes(out), (speech_sec >= min_speech_sec and len(out) > 0)


def pcm_to_wav(pcm_bytes: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class AudioRecorder:
    def __init__(
        self,
        mic: str = "",
        adapter: PlatformAdapter | None = None,
        on_level: Callable[[float], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.mic = mic
        self.adapter = adapter or get_adapter()
        self.on_level = on_level
        self.on_error = on_error
        self._proc: asyncio.subprocess.Process | None = None
        self._buf = bytearray()
        self._reader_task: asyncio.Task | None = None
        self._stopped = False

    async def start(self) -> None:
        cmd = self.adapter.build_recorder_command(mic=self.mic, sample_rate=SAMPLE_RATE, channels=CHANNELS)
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
                chunk = await self._proc.stdout.read(1920)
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
            return pcm_to_wav(filtered_pcm if has_speech else raw_pcm), duration_secs, has_speech
        return pcm_to_wav(raw_pcm), duration_secs, duration_secs >= 0.3
