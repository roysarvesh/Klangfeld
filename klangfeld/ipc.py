"""Cross-platform local IPC server & client (Unix domain socket on Linux/macOS, Named Pipe on Windows)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

from .config import ensure_secure_dir


class IPCServer:
    """Asyncio local IPC server speaking newline-delimited JSON (NDJSON)."""

    def __init__(
        self,
        endpoint: str,
        handler: Callable[[str, dict[str, Any]], Awaitable[Any]],
    ) -> None:
        self.endpoint = endpoint
        self.handler = handler
        self._server: asyncio.AbstractServer | None = None
        self._subscribers: set[asyncio.StreamWriter] = set()

    @property
    def is_windows_pipe(self) -> bool:
        return self.endpoint.startswith(r"\\.\pipe\\")

    async def start(self) -> None:
        if self.is_windows_pipe or sys.platform.startswith("win"):
            # On Windows, ProactorEventLoop supports start_serving_pipe / Named Pipes;
            # fallback to localhost loopback if not on Windows during cross-platform tests.
            loop = asyncio.get_running_loop()
            if hasattr(loop, "start_serving_pipe"):
                await loop.start_serving_pipe(
                    lambda: _PipeProtocol(self), self.endpoint
                )
                return
            raise RuntimeError("Windows Named Pipe requires ProactorEventLoop on Windows")

        sock_path = Path(self.endpoint)
        ensure_secure_dir(sock_path.parent)
        if sock_path.exists():
            sock_path.unlink()

        self._server = await asyncio.start_unix_server(
            self._handle_client, path=str(sock_path)
        )
        try:
            os.chmod(sock_path, stat.S_IRUSR | stat.S_IWUSR)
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
        if not self.is_windows_pipe:
            sock_path = Path(self.endpoint)
            if sock_path.exists():
                try:
                    sock_path.unlink()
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


class _PipeProtocol(asyncio.Protocol):
    """Minimal asyncio Protocol adapter for Windows Named Pipes."""

    def __init__(self, server: IPCServer) -> None:
        self.server = server
        self.transport: asyncio.Transport | None = None
        self._buf = ""

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def data_received(self, data: bytes) -> None:
        self._buf += data.decode("utf-8", errors="replace")
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.strip()
            if line:
                asyncio.create_task(self._dispatch(line))

    async def _dispatch(self, line: str) -> None:
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            result = await self.server.handler(req.get("method", ""), req.get("params") or {})
            resp = {"id": req_id, "ok": True, "result": result}
        except Exception as exc:
            resp = {"id": req_id, "ok": False, "error": str(exc)}
        if self.transport:
            self.transport.write((json.dumps(resp) + "\n").encode("utf-8"))


async def ipc_call(
    endpoint: str,
    method: str,
    params: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> Any:
    """Send a single NDJSON RPC call over Unix socket (Linux/macOS) or Named Pipe (Windows)."""
    if endpoint.startswith(r"\\.\pipe\\"):
        return await _windows_pipe_call(endpoint, method, params or {}, timeout)

    reader, writer = await asyncio.wait_for(
        asyncio.open_unix_connection(str(endpoint)), timeout=timeout
    )
    try:
        req = {"id": 1, "method": method, "params": params or {}}
        writer.write((json.dumps(req) + "\n").encode("utf-8"))
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=timeout)
        if not line:
            raise ConnectionError("Empty response from klangfeld-d")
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


async def _windows_pipe_call(
    pipe_name: str, method: str, params: dict[str, Any], timeout: float
) -> Any:
    def _sync_pipe() -> Any:
        with open(pipe_name, "r+b", buffering=0) as f:
            req = json.dumps({"id": 1, "method": method, "params": params}) + "\n"
            f.write(req.encode("utf-8"))
            line = f.readline().decode("utf-8")
            resp = json.loads(line)
            if not resp.get("ok"):
                raise RuntimeError(resp.get("error") or "Unknown IPC error")
            return resp.get("result")

    return await asyncio.wait_for(asyncio.to_thread(_sync_pipe), timeout=timeout)
