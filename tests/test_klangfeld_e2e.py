import asyncio
import json
from klangfeld.config import KlangfeldConfig
from klangfeld.daemon import KlangfeldDaemon
from klangfeld.engines import EngineManager
from klangfeld.history import HistoryStore
from klangfeld.injector import TextInjector
from klangfeld.ipc import ipc_call
from klangfeld.platform import LinuxAdapter


def test_klangfeld_e2e_ipc_bypass_and_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")
    sock = str(tmp_path / "klangfeld.sock")
    adp = LinuxAdapter()
    caps = adp.detect_capabilities(
        env={"XDG_SESSION_TYPE": "x11"},
        which_fn=lambda c: f"/usr/bin/{c}" if c in ("pw-record", "xclip", "xdotool") else None,
    )

    async def fake_run(cmd, stdin_bytes=None, timeout=8.0):
        return 0, "", ""

    def fake_post(url, data, headers, timeout):
        return 200, json.dumps({"choices": [{"message": {"content": "Polished email body."}}]})

    daemon = KlangfeldDaemon(
        endpoint=sock,
        cfg=KlangfeldConfig(auto_paste=True),
        adapter=adp,
        caps=caps,
        engines=EngineManager(http_post=fake_post),
        injector=TextInjector(caps, adapter=adp, runner=fake_run),
        history=HistoryStore(db_path=tmp_path / "h.db"),
    )

    async def scenario():
        await daemon.start()
        try:
            # 1. Short clean dictation -> bypasses LLM
            r1 = await ipc_call(sock, "process_raw", {"raw": "um ship it today", "secs": 1.0})
            assert r1["out"] == "Ship it today."
            assert r1["injected"] is True

            # 2. Email mode -> hits LLM & caches prefix
            r2 = await ipc_call(sock, "process_raw", {"raw": "please send the report", "secs": 1.5, "mode": "email"})
            assert r2["out"] == "Polished email body."

            st = await ipc_call(sock, "status")
            assert st["state"] == "Idle"
            assert st["harness"]["llm_bypassed"] == 1
            assert st["harness"]["llm_calls"] == 1

            undo = await ipc_call(sock, "undo")
            assert undo["ok"] is True
        finally:
            await daemon.stop()

    asyncio.run(scenario())
