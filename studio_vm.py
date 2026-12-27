"""Chat-facing transport. Programs run in a disposable guest or fail closed."""
import asyncio
import contextlib
import json
import os
import socket
import stat
import struct

MAX_FRAME = 40 * 1024**2


def address():
    return os.environ.get("STUDIO_WORKSPACE_SOCKET", "/run/strata-workspace.sock")


def enabled():
    path = address()
    if not path or not hasattr(socket, "AF_UNIX"):
        return False
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode) and os.access(path, os.W_OK)
    except OSError:
        return False


async def _write(writer, obj):
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) > MAX_FRAME:
        raise ValueError("Richiesta troppo grande per l’area di lavoro.")
    writer.write(struct.pack(">I", len(data)))
    writer.write(data)
    await writer.drain()


async def _read(reader, limit):
    n, = struct.unpack(">I", await reader.readexactly(4))
    if not 0 < n <= limit:
        raise ValueError("Risposta dell’area di lavoro non valida.")
    msg = json.loads(await reader.readexactly(n))
    if not isinstance(msg, dict):
        raise ValueError("Risposta dell’area di lavoro non valida.")
    return msg


async def run(request, handler):
    render = request.get("mode") == "render"
    if not enabled():
        raise RuntimeError("Il servizio dell’area di lavoro non è disponibile.")
    async with asyncio.timeout(25 if render else 148):
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(address()), timeout=3)
        try:
            await _write(writer, request)
            for _ in range(18):
                msg = await _read(reader, 4 * 1024**2 if render else MAX_FRAME)
                kind = msg.get("kind")
                if kind == "result":
                    return msg
                if kind == "error" and msg.get("code") in ("busy", "timeout"):
                    raise RuntimeError("Area di lavoro occupata o tempo terminato. Riprova tra poco.")
                if kind not in (("resource","offline") if render else ("fetch",)):
                    raise RuntimeError("Il servizio dell’area di lavoro è temporaneamente indisponibile.")
                await _write(writer, await handler(msg))
            raise ValueError("Numero eccessivo di letture dall’area di lavoro.")
        finally:
            # Explicit cancellation closes this socket, independent of browser connectivity.
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()
