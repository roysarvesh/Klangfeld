"""ASR & LLM engines: Groq BYOK, OpenAI-compatible, whisper.cpp local ASR, and local LLM fallback."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .config import VoxaConfig, resolve_api_key


@dataclass
class EngineResult:
    text: str
    backend: str  # "groq" | "openai" | "local-whisper" | "local-llm" | "deterministic"


def _encode_multipart(fields: dict[str, str], file_field: str, filename: str, file_bytes: bytes) -> tuple[bytes, str]:
    boundary = f"----VoxaBoundary{uuid.uuid4().hex}"
    body = bytearray()
    for k, v in fields.items():
        if v == "":
            continue
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
        body.extend(v.encode("utf-8"))
        body.extend(b"\r\n")

    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'.encode("utf-8")
    )
    body.extend(b"Content-Type: audio/wav\r\n\r\n")
    body.extend(file_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("utf-8"))
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def _http_post_bytes(
    url: str,
    data: bytes,
    headers: dict[str, str],
    timeout: float = 45.0,
) -> tuple[int, str]:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", errors="replace")


def _http_get_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except Exception:
        return False


class EngineManager:
    """Handles cloud BYOK (Groq / OpenAI-compatible) and local offline ASR/LLM fallback."""

    def __init__(
        self,
        http_post: Callable[[str, bytes, dict[str, str], float], tuple[int, str]] | None = None,
        http_ping: Callable[[str, float], bool] | None = None,
        local_runner: Callable[[list[str], float], tuple[int, str, str]] | None = None,
    ) -> None:
        self._http_post = http_post or _http_post_bytes
        self._http_ping = http_ping or _http_get_ok
        self._local_runner = local_runner or self._default_local_runner

    @staticmethod
    def _default_local_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, r.stdout, r.stderr

    def cloud_available(self, cfg: VoxaConfig) -> bool:
        return bool(resolve_api_key(cfg))

    def local_asr_available(self, cfg: VoxaConfig) -> bool:
        parts = shlex.split(cfg.local_asr_cmd)
        if not parts:
            return False
        import shutil
        return bool(shutil.which(parts[0])) and Path(cfg.local_asr_model).exists()

    def local_llm_available(self, cfg: VoxaConfig) -> bool:
        base = cfg.local_llm_base_url.rstrip("/")
        return self._http_ping(f"{base}/models", 1.5)

    async def transcribe(self, wav_bytes: bytes, cfg: VoxaConfig) -> EngineResult:
        mode = cfg.engine
        api_key = resolve_api_key(cfg)

        if mode == "local" or (mode == "auto" and (cfg.prefer_offline or not api_key)):
            return await self._transcribe_local(wav_bytes, cfg)

        if mode in ("groq", "openai", "auto") and api_key:
            try:
                return await self._transcribe_cloud(wav_bytes, cfg, api_key)
            except Exception:
                if mode == "auto" and self.local_asr_available(cfg):
                    return await self._transcribe_local(wav_bytes, cfg)
                raise

        if self.local_asr_available(cfg):
            return await self._transcribe_local(wav_bytes, cfg)

        raise RuntimeError(
            "No transcription backend ready: set GROQ_API_KEY / VOXA_API_KEY or configure local whisper.cpp"
        )

    async def _transcribe_cloud(
        self, wav_bytes: bytes, cfg: VoxaConfig, api_key: str
    ) -> EngineResult:
        hint = ", ".join(d.get("to", "") for d in cfg.dictionary if d.get("to"))
        hint = re.sub(r"[^\w ,.\-]", "", hint)[:400]
        fields: dict[str, str] = {
            "model": cfg.asr_model,
            "response_format": "text",
            "prompt": hint,
        }
        if cfg.language and cfg.language != "auto":
            fields["language"] = cfg.language

        body, content_type = _encode_multipart(fields, "file", "voxa.wav", wav_bytes)
        url = f"{cfg.cloud_base_url.rstrip('/')}/audio/transcriptions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": content_type,
        }
        status, resp_text = await asyncio.to_thread(self._http_post, url, body, headers, 60.0)
        if status >= 400:
            raise RuntimeError(f"Cloud ASR HTTP {status}: {resp_text[:200]}")
        backend = "groq" if "groq.com" in cfg.cloud_base_url else "openai"
        return EngineResult(text=resp_text.strip(), backend=backend)

    async def _transcribe_local(self, wav_bytes: bytes, cfg: VoxaConfig) -> EngineResult:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tf.write(wav_bytes)
            wav_path = tf.name
        try:
            cmd_str = (
                cfg.local_asr_cmd.replace("{file}", wav_path).replace("{model}", cfg.local_asr_model)
            )
            cmd = shlex.split(cmd_str)
            rc, out, err = await asyncio.to_thread(self._local_runner, cmd, 180.0)
            if rc != 0 and not out.strip():
                raise RuntimeError(f"Local ASR failed (rc={rc}): {err[:200]}")
            cleaned = re.sub(r"\[[\d:.\s\->]+\]", "", out)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            return EngineResult(text=cleaned, backend="local-whisper")
        finally:
            try:
                os.unlink(wav_path)
            except OSError:
                pass

    async def chat_cleanup(
        self, prompt: str, cfg: VoxaConfig, smart: bool = False
    ) -> EngineResult | None:
        api_key = resolve_api_key(cfg)
        use_local_first = cfg.engine == "local" or (cfg.engine == "auto" and cfg.prefer_offline)

        if use_local_first:
            res = await self._chat_local(prompt, cfg)
            if res:
                return res
            if cfg.engine == "auto" and api_key:
                return await self._chat_cloud(prompt, cfg, api_key, smart)
            return None

        if api_key and cfg.engine in ("groq", "openai", "auto"):
            try:
                res = await self._chat_cloud(prompt, cfg, api_key, smart)
                if res:
                    return res
            except Exception:
                if cfg.engine == "auto":
                    return await self._chat_local(prompt, cfg)
                raise

        return await self._chat_local(prompt, cfg)

    async def _chat_cloud(
        self, prompt: str, cfg: VoxaConfig, api_key: str, smart: bool
    ) -> EngineResult | None:
        model = cfg.llm_model_smart if smart else cfg.llm_model_fast
        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.2,
            "max_tokens": 2000,
            "messages": [{"role": "user", "content": prompt}],
        }
        url = f"{cfg.cloud_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        status, resp_text = await asyncio.to_thread(
            self._http_post, url, json.dumps(payload).encode("utf-8"), headers, 25.0
        )
        if status >= 400:
            raise RuntimeError(f"Cloud LLM HTTP {status}: {resp_text[:200]}")
        data = json.loads(resp_text)
        content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        if not content:
            return None
        backend = "groq" if "groq.com" in cfg.cloud_base_url else "openai"
        return EngineResult(text=content.strip(), backend=backend)

    async def _chat_local(self, prompt: str, cfg: VoxaConfig) -> EngineResult | None:
        base = cfg.local_llm_base_url.rstrip("/")
        if not self._http_ping(f"{base}/models", 1.5):
            return None
        payload = {
            "model": cfg.local_llm_model,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": prompt}],
        }
        url = f"{base}/chat/completions"
        headers = {"Content-Type": "application/json"}
        try:
            status, resp_text = await asyncio.to_thread(
                self._http_post, url, json.dumps(payload).encode("utf-8"), headers, 30.0
            )
            if status >= 400:
                return None
            data = json.loads(resp_text)
            content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
            if content:
                return EngineResult(text=content.strip(), backend="local-llm")
        except Exception:
            return None
        return None
