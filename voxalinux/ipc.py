"""Local Unix domain socket NDJSON RPC server & client for voxad <-> UI/CLI."""

from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path
from typing import Any, Awaitable, Callable

from .config import ensure_secure_dir


class IPCServer:
    """Asyncio Unix domain socket server speaking newline-delimited JSON."""

    def __init__(
        self,
        sock_path: Path,
        handler: Callable[[str, dict[str, Any]], Awaitable[Any]],
    ) -> None:
        self.sock_path = sock_path
        self.handler = handler
        self._server: asyncio.AbstractServer | None = None
        self._subscribers: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        ensure_secure_dir(self.sock_path.parent)
        if self.sock_path.exists():
            self.sock_path.unlink()

        self._server = await asyncio.start_unix_server(
            self._handle_client, path=str(self.sock_path)
        )
        try:
            os.chmod(self.sock_path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    async def stop(self) -> None:
        for w in list(self._subscribers):
            try:
                w.close()
            except Exception:
                pass
        self._subscribers.clear()
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if self.sock_path.exists():
            try:
                self.sock_path.unlink()
            except OSError:
                pass

    async def broadcast(self, event: str, data: dict[str, Any] | None = None) -> None:
        payload = json.dumps({"event": event, "data": data or {}}) + "\n"
        raw = payload.encode("utf-8")
        dead: list[asyncio.StreamWriter] = []
        for w in self._subscribers:
            try:
                w.write(raw)
                await w.drain()
            except Exception:
                dead.append(w)
        for w in dead:
            self._subscribers.discard(w)

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            while not reader.at_eof():
                line = await reader.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                req_id = None
                try:
                    req = json.loads(text)
                    req_id = req.get("id")
                    method = req.get("method", "")
                    params = req.get("params") or {}
                    if method == "subscribe":
                        self._subscribers.add(writer)
                        resp = {"id": req_id, "ok": True, "result": {"subscribed": True}}
                    else:
                        result = await self.handler(method, params)
                        resp = {"id": req_id, "ok": True, "result": result}
                except Exception as exc:
                    resp = {"id": req_id, "ok": False, "error": str(exc)}

                writer.write((json.dumps(resp) + "\n").encode("utf-8"))
                await writer.drain()
        except Exception:
            pass
        finally:
            self._subscribers.discard(writer)
            try:
                writer.close()
            except Exception:
                pass


async def ipc_call(
    sock_path: Path,
    method: str,
    params: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> Any:
    """Send a single RPC call over Unix socket and return result."""
    reader, writer = await asyncio.wait_for(
        asyncio.open_unix_connection(str(sock_path)), timeout=timeout
    )
    try:
        req = {"id": 1, "method": method, "params": params or {}}
        writer.write((json.dumps(req) + "\n").encode("utf-8"))
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=timeout)
        if not line:
            raise ConnectionError("Empty response from voxad")
        resp = json.loads(line.decode("utf-8"))
        if not resp.get("ok"):
            raise RuntimeError(resp.get("error") or "Unknown IPC error")
        return resp.get("result")
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
