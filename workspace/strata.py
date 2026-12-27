"""Read only public URLs approved by the chat gateway, by their 1-based position."""
import json
import os
import socket
import struct
from pathlib import Path

inputs = tuple(json.loads(os.environ["STRATA_INPUTS"]))
sources = tuple(json.loads(os.environ["STRATA_SOURCES"]))
data = Path("/mnt/data")


def fetch(index):
    """Return original bytes for an approved source number (or its exact URL)."""
    if isinstance(index,str) and index in sources:
        index = sources.index(index) + 1
    if type(index) is not int or not 1 <= index <= len(sources):
        raise ValueError("Scegli una delle fonti autorizzate.")
    with socket.socket(fileno=os.dup(int(os.environ["STRATA_FD"]))) as conn:
        conn.settimeout(22)
        conn.sendall(bytes([index]))
        with conn.makefile("rb") as stream:
            header = stream.read(4)
            if len(header) != 4:
                raise RuntimeError("Servizio di download non disponibile.")
            size, = struct.unpack(">I", header)
            if size > 6 * 1024**2:
                raise ValueError("Risposta troppo grande.")
            body = stream.read(size)
            if not body or len(body)!=size:
                raise ValueError("Impossibile leggere la fonte selezionata.")
            return body


def download(index, name):
    """Save an approved source to a file in /mnt/data."""
    target = data / Path(name).name
    target.write_bytes(fetch(index))
    return target
