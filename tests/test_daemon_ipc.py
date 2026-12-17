import asyncio
import json
from voxalinux.config import VoxaConfig
from voxalinux.daemon import VoxaDaemon
from voxalinux.detector import Capabilities
from voxalinux.engines import EngineManager
from voxalinux.history import HistoryStore
from voxalinux.injector import TextInjector
from voxalinux.ipc import ipc_call


def test_daemon_unix_socket_rpc_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")
    sock = tmp_path / "voxad.sock"
    caps = Capabilities(
        session_type="x11",
        desktop="gnome",
        compositor="Mutter",
        audio_backend="pipewire",
        audio_recorders=["pw-record"],
        injectors=["xdotool"],
        clipboards=["xclip"],
    )

    injected_calls = []

    async def fake_run(cmd, stdin_bytes=None, timeout=8.0):
        injected_calls.append((cmd, stdin_bytes))
        return 0, "", ""

    def fake_post(url, data, headers, timeout):
        return 200, json.dumps({"choices": [{"message": {"content": "Polished output."}}]})

    daemon = VoxaDaemon(
        sock=sock,
        cfg=VoxaConfig(auto_paste=True),
        caps=caps,
        engines=EngineManager(http_post=fake_post),
        injector=TextInjector(caps, runner=fake_run),
        history=HistoryStore(db_path=tmp_path / "h.db"),
    )

    async def scenario():
        await daemon.start()
        try:
            st = await ipc_call(sock, "status")
            assert st["state"] == "Idle"

            res = await ipc_call(
                sock,
                "process_raw",
                {"raw": "um please polish this longer sentence for testing", "secs": 2.0},
            )
            assert res["out"] == "Polished output."
            assert res["injected"] is True

            hist = await ipc_call(sock, "history.list", {})
            assert len(hist) == 1

            rep = await ipc_call(sock, "replay", {"id": hist[0]["id"], "mode": "raw"})
            assert "um please polish" in rep["out"]

            undo = await ipc_call(sock, "undo")
            assert undo["ok"] is True
        finally:
            await daemon.stop()

    asyncio.run(scenario())
    assert any(c[0] == ["xclip", "-selection", "clipboard"] for c in injected_calls)
