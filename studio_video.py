"""Convert uploaded videos to one ordered contact sheet in a disposable guest."""
import base64
import itertools
import json
import math
import re

import studio_vm

VIDEOS = ("mp4", "mov", "m4v", "mkv", "avi", "webm")
MAX_BYTES = 20 * 1024**2
MAX_FRAMES = 16
_MAX_SECONDS = 6 * 3600
_CODE = 'import runpy\nrunpy.run_path("/opt/strata/video.py", run_name="__main__")'
_UNAVAILABLE = "Estrazione video non disponibile. Riprova tra poco."
_DECODE = "Impossibile leggere il video. Esporta una copia in MP4 con codec H.264 e riprova."
_ERRORS = {
    "no_video": "Il file non contiene una traccia video leggibile.",
    "resolution": "Risoluzione video non supportata. Usa un video fino a 9 megapixel per fotogramma.",
    "duration": "Durata video assente o non supportata. Usa una clip con durata nota fino a 6 ore.",
    "orientation": "Rotazione video non supportata. Esporta il video con l’orientamento corretto.",
    "interval": "Scegli un intervallo da 0,25 secondi a 6 ore.",
    "timeout": "Tempo di estrazione video esaurito. Prova con una clip più breve o a risoluzione ridotta.",
    "unavailable": _UNAVAILABLE,
    "decode": _DECODE,
}
_INTERVAL = re.compile(
    r"\b(?:ogni|every)\s+([+-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)|un[oa]?|due|tre|quattro|cinque|dieci)"
    r"\s*(millisecond[io]|ms|second[io]|seconds?|secs?|s|minut[io]|minutes?|min)\b", re.IGNORECASE)
_NUMBERS = {"un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "dieci": 10}


def interval_ms(text):
    match = _INTERVAL.search(text)
    if not match:
        return 0
    value, unit = (v.lower() for v in match.groups())
    factor = 60000 if unit.startswith("min") else 1 if unit.startswith("m") else 1000
    duration = float(_NUMBERS.get(value, value.replace(",", "."))) * factor
    if not 250 <= duration <= _MAX_SECONDS * 1000:
        raise ValueError(_ERRORS["interval"])
    return round(duration)


async def _deny(_):
    # No public inputs or URLs are available to this job.
    return {"data": ""}


def _number(x):
    return type(x) in (float, int) and 0 <= x <= _MAX_SECONDS and math.isfinite(x)


def _read(result):
    if (not isinstance(result, dict) or result.get("ok") is not True
            or not isinstance(result.get("log"), str) or len(result["log"]) > 4000):
        raise ValueError(_UNAVAILABLE)
    try:
        meta = json.loads(result["log"])
        if not isinstance(meta, dict):
            raise TypeError
    except (ValueError, TypeError, RecursionError):
        raise ValueError(_DECODE) from None
    if "error" in meta:
        raise ValueError(_ERRORS.get(str(meta["error"]), _DECODE))
    try:
        count, times = meta["frames"], meta["timestamps"]
        if (set(meta) != {"frames", "timestamps", "duration", "step", "capped"}
                or type(count) is not int or not 1 <= count <= MAX_FRAMES
                or not isinstance(times, list) or len(times) != count
                or type(meta["capped"]) is not bool
                or not _number(meta["duration"]) or not meta["duration"]
                or not _number(meta["step"]) or meta["step"] < 0.25
                or not all(_number(t) and t <= meta["duration"] for t in times)
                or any(a >= b for a, b in itertools.pairwise(times))):
            raise TypeError
        files = result["files"]
        if (not isinstance(files, list) or len(files) != 1 or not isinstance(files[0], dict)
                or files[0].get("name") != "mosaic.jpg" or not isinstance(files[0].get("data"), str)
                or not 0 < len(files[0]["data"]) <= 16 * 1024**2):
            raise TypeError
        raw = base64.b64decode(files[0]["data"], validate=True)
        if not raw.startswith(b"\xff\xd8\xff") or not raw.endswith(b"\xff\xd9"):
            raise TypeError
    except (ValueError, KeyError, TypeError, OverflowError):
        raise ValueError(_DECODE) from None
    return meta, raw


async def prepare(name, data, text, emit):
    from studio_tools import _context, _parse

    if not data or len(data) > MAX_BYTES:
        raise ValueError("Carica un video non vuoto di massimo 20 MiB.")
    interval = interval_ms(text)
    await emit({"kind": "tool", "label": f"Estrazione dei fotogrammi · {name}"})
    job = {"code": _CODE, "sources": [], "files": [
        {"name": "source.video", "data": base64.b64encode(data).decode("ascii")},
        {"name": "interval.txt", "data": base64.b64encode(str(interval).encode("ascii")).decode("ascii")},
    ]}
    try:
        result = await studio_vm.run(job, _deny)
    except (OSError, EOFError, RuntimeError, ValueError):
        raise ValueError(_UNAVAILABLE) from None
    info, raw = _read(result)
    # Use the same isolated JPEG validator and storage budget as normal attachments.
    image = (await _parse("jpg", raw))["image"]
    n = info["frames"]
    step = f'{info["step"]:g}'.replace(".", ",")
    label = f"Mosaico · {n} " + ("fotogramma" if n == 1 else "fotogrammi") + f" · passo {step} s"
    if info["capped"]:
        label += f" · intervallo aumentato per il limite di {MAX_FRAMES} fotogrammi"
    await emit({"kind": "result", "label": label, "video": info})
    context = _context(
        "Mosaico video. Leggi i fotogrammi numerati da sinistra a destra, riga per riga dall’alto. "
        "I tempi sulle tessere e in timestamps sono gli istanti osservati, espressi in secondi nei dati. "
        "Hai solo questi campioni visivi, senza audio. Distingui le osservazioni dalle ipotesi e non "
        "attribuire al video eventi non visibili tra due campioni. Se capped è vero, indica che il passo "
        "è aumentato per rispettare il limite di 16 fotogrammi.",
        {"file": name, **info})
    return [context, {"type": "image_url", "image_url": {"url": image}}]
