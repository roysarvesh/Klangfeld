"""Cross-platform 16 kHz mono 16-bit PCM audio capture, preprocessing, & RMS VAD silence gating."""

from __future__ import annotations

import asyncio
import io
import math
import struct
import wave
from dataclasses import dataclass
from typing import Callable

from .platform import PlatformAdapter, get_adapter

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2


@dataclass
class PreprocessResult:
    wav_bytes: bytes
    duration_secs: float
    speech_secs: float
    rms_peak: float
    noise_floor: float
    has_speech: bool
    skipped_reason: str = ""


def compute_rms(pcm_bytes: bytes) -> float:
    n = len(pcm_bytes) // 2
    if n == 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", pcm_bytes[: n * 2])
    sq = sum(s * s for s in samples)
    return math.sqrt(sq / n) / 32768.0


def _remove_dc_offset(samples: list[int]) -> list[int]:
    if not samples:
        return samples
    mean = sum(samples) / len(samples)
    if abs(mean) < 1.0:
        return samples
    return [max(-32768, min(32767, int(round(s - mean)))) for s in samples]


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


def preprocess_audio(
    pcm_bytes: bytes,
    rms_threshold: float = 0.008,
    min_speech_sec: float = 0.25,
    vad_enabled: bool = True,
    frame_ms: int = 30,
) -> PreprocessResult:
    """
    Stage 2 Audio Preprocessing:
    1. Empty/short check.
    2. DC-offset removal.
    3. 20th-percentile noise floor estimation across 30ms frames.
    4. VAD silence gating.
    5. Gentle peak normalization (scale toward 0.7 peak when 0.02 < peak < 0.7).
    """
    n_samples = len(pcm_bytes) // SAMPLE_WIDTH
    duration_secs = n_samples / float(SAMPLE_RATE)
    if n_samples == 0 or duration_secs < 0.15:
        return PreprocessResult(
            wav_bytes=pcm_to_wav(b""),
            duration_secs=duration_secs,
            speech_secs=0.0,
            rms_peak=0.0,
            noise_floor=0.0,
            has_speech=False,
            skipped_reason="too_short",
        )

    raw_samples = list(struct.unpack(f"<{n_samples}h", pcm_bytes[: n_samples * SAMPLE_WIDTH]))
    centered = _remove_dc_offset(raw_samples)
    centered_pcm = struct.pack(f"<{len(centered)}h", *centered)

    # Frame RMS distribution for noise floor + peak
    samples_per_frame = max(1, int(SAMPLE_RATE * (frame_ms / 1000.0)))
    frame_rms: list[float] = []
    for idx in range(0, len(centered), samples_per_frame):
        blk = centered[idx : idx + samples_per_frame]
        if blk:
            sq = sum(s * s for s in blk)
            frame_rms.append(math.sqrt(sq / len(blk)) / 32768.0)

    sorted_rms = sorted(frame_rms) if frame_rms else [0.0]
    p20_idx = min(len(sorted_rms) - 1, max(0, int(0.20 * (len(sorted_rms) - 1))))
    noise_floor = sorted_rms[p20_idx]
    rms_peak = max(frame_rms) if frame_rms else 0.0

    if vad_enabled:
        gated_pcm, has_speech = apply_vad_gate(
            centered_pcm,
            rms_threshold=rms_threshold,
            min_speech_sec=min_speech_sec,
            frame_ms=frame_ms,
        )
    else:
        gated_pcm = centered_pcm
        has_speech = duration_secs >= max(0.3, min_speech_sec)

    speech_secs = (len(gated_pcm) // SAMPLE_WIDTH) / float(SAMPLE_RATE)
    if not has_speech:
        return PreprocessResult(
            wav_bytes=pcm_to_wav(centered_pcm),
            duration_secs=duration_secs,
            speech_secs=0.0,
            rms_peak=rms_peak,
            noise_floor=noise_floor,
            has_speech=False,
            skipped_reason="silence",
        )

    # Gentle peak normalization on kept speech frames
    g_n = len(gated_pcm) // SAMPLE_WIDTH
    g_samples = list(struct.unpack(f"<{g_n}h", gated_pcm[: g_n * SAMPLE_WIDTH]))
    peak = max((abs(s) for s in g_samples), default=0) / 32768.0
    if 0.02 < peak < 0.7:
        gain = min(4.0, 0.7 / peak)
        g_samples = [max(-32768, min(32767, int(round(s * gain)))) for s in g_samples]
        gated_pcm = struct.pack(f"<{len(g_samples)}h", *g_samples)

    return PreprocessResult(
        wav_bytes=pcm_to_wav(gated_pcm),
        duration_secs=duration_secs,
        speech_secs=speech_secs,
        rms_peak=rms_peak,
        noise_floor=noise_floor,
        has_speech=True,
        skipped_reason="",
    )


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

    async def stop_raw(self) -> bytes:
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
        return bytes(self._buf)

    async def stop(
        self,
        vad_enabled: bool = True,
        vad_rms_threshold: float = 0.008,
        vad_min_speech_sec: float = 0.25,
    ) -> tuple[bytes, float, bool]:
        raw_pcm = await self.stop_raw()
        res = preprocess_audio(
            raw_pcm,
            rms_threshold=vad_rms_threshold,
            min_speech_sec=vad_min_speech_sec,
            vad_enabled=vad_enabled,
        )
        return res.wav_bytes, res.duration_secs, res.has_speech
