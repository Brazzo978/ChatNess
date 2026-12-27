"""Resident, offline, single-flight text ranking for the two chat gateways."""
import hashlib
import json
from pathlib import Path
import pwd
import socket
import struct
import os

MODEL = Path(os.environ["CHAT_RANK_MODEL"])
SOCKET = "/run/strata-local-rank/rank.sock"
manifest = (MODEL / "download-manifest.json").read_bytes()
if hashlib.sha256(manifest).hexdigest() != "02aebba0eb5baf9e20d589cc86dbfa70117eb18353343020e1ee0e4dbe55eb6b":
    raise ValueError("manifest checksum")
for filename, checksum in json.loads(manifest)["sha256"].items():
    with (MODEL / filename).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
            raise ValueError("model checksum")

import torch
from transformers import AutoModel, AutoTokenizer

torch.set_num_threads(3)
torch.set_num_interop_threads(1)
tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True, trust_remote_code=False)
model = AutoModel.from_pretrained(MODEL, local_files_only=True, use_safetensors=True,
                                  trust_remote_code=False).cpu().eval()


@torch.inference_mode()
def rank(data):
    q, rows = data
    if not isinstance(q, str) or not 1 <= len(q) <= 500 or not isinstance(rows, list) or not 2 <= len(rows) <= 24:
        raise ValueError
    if any(not isinstance(s, str) or len(s) > 500 for s in rows):
        raise ValueError
    tokens = tokenizer(["query: " + q, *("passage: " + s for s in rows)],
                       max_length=128, padding=True, truncation=True, return_tensors="pt")
    mask = tokens["attention_mask"].unsqueeze(-1)
    vectors = torch.nn.functional.normalize((model(**tokens).last_hidden_state * mask).sum(1)
                                            / mask.sum(1).clamp(min=1), dim=1)
    return (vectors[1:] @ vectors[0]).tolist()


def handle(client):
    _, uid, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid and pwd.getpwuid(uid).pw_name not in tuple(filter(None, os.getenv("CHAT_RANK_ALLOWED_USERS", "").split(","))):
        return
    client.settimeout(1.0)
    with client.makefile("rb") as source:
        payload = source.readline(65536)
    if not payload.endswith(b"\n"):
        return
    scores = rank(json.loads(payload))
    client.sendall(json.dumps(scores, allow_nan=False).encode() + b"\n")


with socket.socket(socket.AF_UNIX) as server:
    Path(SOCKET).unlink(missing_ok=True)
    server.bind(SOCKET)
    os.chmod(SOCKET, 0o666)  # dynamic service UIDs checked with SO_PEERCRED above
    server.listen(5)
    print("E5 CPU ready", flush=True)
    while True:
        client, _ = server.accept()
        with client:
            try:
                handle(client)
            except (OSError, KeyError, TypeError, ValueError, RecursionError, RuntimeError):
                pass
