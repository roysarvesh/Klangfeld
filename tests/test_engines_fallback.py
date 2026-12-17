import asyncio
import json
from voxalinux.config import VoxaConfig
from voxalinux.engines import EngineManager


def test_cloud_groq_and_offline_fallback(tmp_path, monkeypatch):
    model_file = tmp_path / "ggml-base.en.bin"
    model_file.write_bytes(b"fake-model")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")

    cfg = VoxaConfig(
        engine="auto",
        local_asr_cmd="echo -m {model} -f {file}",
        local_asr_model=str(model_file),
    )

    def fake_post(url, data, headers, timeout):
        if "audio/transcriptions" in url:
            return 200, "hello from groq"
        return 200, json.dumps({"choices": [{"message": {"content": "Hello from Groq."}}]})

    eng = EngineManager(http_post=fake_post)
    res = asyncio.run(eng.transcribe(b"RIFFfake", cfg))
    assert res.backend == "groq"
    assert res.text == "hello from groq"

    llm = asyncio.run(eng.chat_cleanup("clean this", cfg))
    assert llm is not None
    assert llm.backend == "groq"
    assert llm.text == "Hello from Groq."


def test_auto_fallback_to_local_when_cloud_fails(tmp_path, monkeypatch):
    model_file = tmp_path / "ggml-base.en.bin"
    model_file.write_bytes(b"fake-model")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")
    monkeypatch.setattr("shutil.which", lambda c: "/usr/bin/whisper-cli" if c == "whisper-cli" else None)

    cfg = VoxaConfig(
        engine="auto",
        local_asr_cmd="whisper-cli -m {model} -f {file}",
        local_asr_model=str(model_file),
    )

    def failing_post(url, data, headers, timeout):
        return 503, "Service Unavailable"

    def fake_local_runner(cmd, timeout):
        return 0, "[00:00:00.000 --> 00:00:02.000]  offline whisper works", ""

    eng = EngineManager(
        http_post=failing_post,
        http_ping=lambda url, t: True,
        local_runner=fake_local_runner,
    )
    res = asyncio.run(eng.transcribe(b"RIFFfake", cfg))
    assert res.backend == "local-whisper"
    assert res.text == "offline whisper works"
