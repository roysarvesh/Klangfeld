import asyncio
import io
import struct
import wave

from klangfeld.audio import SAMPLE_RATE, preprocess_audio
from klangfeld.audio_create import AudioCreator, synthesize_harmonic_chime


def _pcm_samples(val: int, ms: int) -> bytes:
    n = int(SAMPLE_RATE * ms / 1000)
    return struct.pack(f"<{n}h", *([val] * n))


def _alternating_speech(amplitude: int, ms: int) -> bytes:
    n = int(SAMPLE_RATE * ms / 1000)
    vals = [amplitude if (i % 16) < 8 else -amplitude for i in range(n)]
    return struct.pack(f"<{n}h", *vals)


def test_preprocess_skips_too_short_and_silence():
    too_short = _alternating_speech(4000, 50)
    r_short = preprocess_audio(too_short)
    assert r_short.has_speech is False
    assert r_short.skipped_reason == "too_short"

    silent = _pcm_samples(0, 700)
    r_sil = preprocess_audio(silent)
    assert r_sil.has_speech is False
    assert r_sil.skipped_reason == "silence"


def test_preprocess_dc_offset_removal_and_normalization():
    # Quiet speech riding on a +2000 DC offset should still be centered, kept, and normalized
    n = int(SAMPLE_RATE * 500 / 1000)
    vals = [2000 + (1500 if (i % 16) < 8 else -1500) for i in range(n)]
    pcm = struct.pack(f"<{n}h", *vals)

    res = preprocess_audio(pcm, rms_threshold=0.008, min_speech_sec=0.2)
    assert res.has_speech is True
    assert res.skipped_reason == ""
    assert res.rms_peak > 0.02

    with wave.open(io.BytesIO(res.wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 16000
        frames = wf.readframes(wf.getnframes())
        out_samples = struct.unpack(f"<{len(frames)//2}h", frames)
        # Normalized peak should exceed original 1500 amplitude
        assert max(abs(s) for s in out_samples) > 4000


def test_audio_creator_chime_and_tts_frames():
    chime_wav = synthesize_harmonic_chime(duration_secs=0.2)
    with wave.open(io.BytesIO(chime_wav), "rb") as wf:
        assert wf.getframerate() == 16000
        assert wf.getnchannels() == 1

    frames = []

    async def on_frame(frame):
        frames.append(frame)

    creator = AudioCreator(os_name="linux", which_fn=lambda _: None)
    res = asyncio.run(creator.create_audio(text="Hello", mode="auto", play=False, on_frame=on_frame, frame_count=5))
    assert res.ok is True
    assert res.kind == "chime"
    assert res.frames_emitted == 5
    assert len(frames) == 5
    assert frames[-1]["progress"] == 1.0
