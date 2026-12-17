import struct
import wave
import io

from voxalinux.audio import (
    SAMPLE_RATE,
    apply_vad_gate,
    build_recorder_command,
    compute_rms,
    pcm_to_wav,
)


def _tone_pcm(amplitude: int, duration_ms: int) -> bytes:
    n = int(SAMPLE_RATE * duration_ms / 1000)
    return struct.pack(f"<{n}h", *([amplitude] * n))


def test_compute_rms_silence_vs_signal():
    silence = _tone_pcm(0, 100)
    loud = _tone_pcm(8000, 100)
    assert compute_rms(silence) == 0.0
    assert compute_rms(loud) > 0.2


def test_vad_gate_rejects_silence_and_keeps_speech():
    silence = _tone_pcm(0, 600)
    out_sil, has_sil = apply_vad_gate(silence, rms_threshold=0.01, min_speech_sec=0.2)
    assert has_sil is False
    assert len(out_sil) == 0

    mixed = _tone_pcm(0, 300) + _tone_pcm(6000, 400) + _tone_pcm(0, 300)
    out_mix, has_mix = apply_vad_gate(mixed, rms_threshold=0.01, min_speech_sec=0.2)
    assert has_mix is True
    assert len(out_mix) > 0


def test_pcm_to_wav_header():
    pcm = _tone_pcm(1000, 100)
    wav = pcm_to_wav(pcm)
    with wave.open(io.BytesIO(wav), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000


def test_build_recorder_command_preference():
    cmd = build_recorder_command(
        mic="alsa_input.usb",
        which_fn=lambda c: "/usr/bin/pw-record" if c == "pw-record" else None,
    )
    assert cmd[0] == "pw-record"
    assert "--target" in cmd
    assert "alsa_input.usb" in cmd
