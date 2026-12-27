"""Optional account context and in-app reminders. Reading a schedule never runs a prompt."""

import asyncio
from datetime import datetime, timedelta, timezone
import os
import re
import secrets
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import studio_api as studio

MAX_TEXT = 2000
MAX_AUTOMATIONS = 40
MAX_REQUEST = 32 * 1024  # A non-BMP character can use twelve bytes when escaped in JSON.
_UTC = timezone.utc
_LOCAL_MINUTE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
_UTC_SECOND = re.compile(_LOCAL_MINUTE.pattern + r":[0-9]{2}Z")
_ZONE = re.compile(r"(?:[A-Za-z0-9_+-]+/)+[A-Za-z0-9_+-]+")
_ITEM = re.compile(r"automations/([a-f0-9]{32})(/dismiss)?")
_CONTROLS = re.compile(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_PERIODS = {"daily": 1, "weekly": 7}
_SCHEDULE = {"scheduled_at", "timezone", "recurrence"}
_EDITABLE = _SCHEDULE | {"kind", "text"}


def initialize(store):
    with store.connect(write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS studio_personal_context(
                owner INTEGER PRIMARY KEY,
                enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
                text TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS studio_automations(
                owner INTEGER NOT NULL,
                id TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('reminder','prompt')),
                text TEXT NOT NULL,
                scheduled_at TEXT NOT NULL,
                timezone TEXT NOT NULL,
                recurrence TEXT NOT NULL CHECK(recurrence IN ('none','daily','weekly')),
                paused INTEGER NOT NULL CHECK(paused IN (0,1)),
                next_at INTEGER,
                dismissed_at INTEGER,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(owner,id)
            )
        """)


def _text(value, label, *, required=True):
    value = studio.checked_text(value, MAX_TEXT, label, required=required)
    if _CONTROLS.search(value):
        raise studio.Failure(f"{label} contiene caratteri non validi.")
    return value.strip()


def _bool(value):
    if type(value) is not bool:
        raise studio.Failure("Stato non valido.")
    return value


def _utc(stamp):
    return datetime.fromtimestamp(stamp, _UTC)


def _stamp(stamp):
    return _utc(stamp).isoformat(timespec="seconds").replace("+00:00", "Z")


def _context(row):
    if row is None:
        return {"enabled": False, "text": "", "updated_at": None}
    return {**dict(row), "enabled": bool(row["enabled"])}


def personal_context(store, owner, method="GET", data=None):
    if method == "PUT":
        if data.keys() != {"enabled", "text"}:
            raise studio.Failure("Dati del contesto non validi.")
        enabled = _bool(data["enabled"])
        text = _text(data["text"], "Contesto", required=False)
    with store.connect(write=method != "GET") as db:
        if method == "DELETE":
            db.execute("DELETE FROM studio_personal_context WHERE owner=?", (owner,))
            return _context(None)
        if method == "PUT":
            db.execute("""
                INSERT INTO studio_personal_context VALUES (?,?,?,?)
                ON CONFLICT(owner) DO UPDATE SET enabled=excluded.enabled, text=excluded.text,
                    updated_at=excluded.updated_at
                WHERE enabled<>excluded.enabled OR text<>excluded.text
            """, (owner, enabled, text, studio.now()))
        return _context(db.execute(
            "SELECT enabled,text,updated_at FROM studio_personal_context WHERE owner=?", (owner,)
        ).fetchone())


def personal_instruction(store, owner):
    with store.connect() as db:
        row = db.execute(
            "SELECT text FROM studio_personal_context WHERE owner=? AND enabled=1", (owner,)
        ).fetchone()
        return row["text"] if row else ""


def _zone(value):
    if value == "UTC":
        return _UTC
    if (isinstance(value, str) and len(value) <= 64 and _ZONE.fullmatch(value)
            and not value.startswith(("posix/", "right/"))):
        try:
            return ZoneInfo(value)
        except ZoneInfoNotFoundError:
            pass
    raise studio.Failure("Seleziona un fuso orario IANA valido.")


def _local(value):
    if isinstance(value, str) and _LOCAL_MINUTE.fullmatch(value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    raise studio.Failure("Usa una data e un’ora locali valide.")


def _occurrence_input(value):
    if isinstance(value, str) and _UTC_SECOND.fullmatch(value):
        try:
            return int(datetime.fromisoformat(value).timestamp())
        except (ValueError, OverflowError, OSError):
            pass
    raise studio.Failure("Occorrenza non valida.")


def _occurs_at(local, zone):
    # fold=0 picks the earlier instant for an ambiguous time and shifts a missing time by the gap.
    return int(local.replace(tzinfo=zone, fold=0).timestamp())


def _first_at(item, current):
    local = _local(item["scheduled_at"])
    zone = _zone(item["timezone"])
    if not 1970 <= local.year <= 9998:
        raise studio.Failure("Usa una data futura valida.")
    first = _occurs_at(local, zone)
    if _utc(first).astimezone(zone).replace(tzinfo=None) != local:
        raise studio.Failure("Quest’ora non esiste nel fuso selezionato. Scegli un altro orario.")
    if first <= current:
        raise studio.Failure("Scegli una data e un’ora future.")
    return first


def _occurrence_near(item, reference, *, after):
    """Find a recurrence beside the reference without iterating through missed dates."""
    local = _local(item["scheduled_at"])
    zone = _zone(item["timezone"])
    period = _PERIODS[item["recurrence"]]
    days_since_start = (_utc(reference).astimezone(zone).date() - local.date()).days
    offset = max(0, days_since_start // period) * period
    nominal = local + timedelta(days=offset)
    candidate = _occurs_at(nominal, zone)
    if after and candidate <= reference:
        candidate = _occurs_at(nominal + timedelta(days=period), zone)
    elif not after and candidate > reference and offset:
        candidate = _occurs_at(nominal - timedelta(days=period), zone)
    return candidate


def _due(item, current):
    pending = item["next_at"]
    if item["paused"] or pending is None or pending > current:
        return None
    if item["recurrence"] == "none":
        return pending
    candidate = _occurrence_near(item, current, after=False)
    return candidate if pending <= candidate <= current else pending


def _record(item, due=None):
    public = {key: item[key] for key in ("id", "kind", "text", "scheduled_at", "timezone",
                                         "recurrence", "updated_at")}
    next_at = item["next_at"] if due is None else due
    return {**public, "paused": bool(item["paused"]), "next_at": _stamp(next_at)
            if next_at is not None else None}


def _list(db, owner, current):
    automations, alerts = [], []
    for row in db.execute("""
        SELECT * FROM studio_automations WHERE owner=?
        ORDER BY paused,next_at IS NULL,next_at,updated_at DESC,id
    """, (owner,)):
        due = _due(row, current)
        record = _record(row, due)
        automations.append(record)
        if due is not None:
            local = _utc(due).astimezone(_zone(row["timezone"]))
            alerts.append({**record, "occurrence_at": _stamp(due),
                           "occurrence_at_local": local.replace(tzinfo=None).isoformat(timespec="minutes")})
    alerts.sort(key=lambda alert: alert["occurrence_at"])
    return {"automations": automations, "due": alerts}


def _change(db, owner, item, data, current):
    creating = item is None
    if (creating and data.keys() != _EDITABLE
            or not creating and (not data or data.keys() - (_EDITABLE | {"paused"}))):
        raise studio.Failure("Dati dell’attività non validi.")
    updated = {**(item or {}), **data}
    if updated["kind"] not in ("reminder", "prompt"):
        raise studio.Failure("Tipo di attività non valido.")
    if updated["recurrence"] not in ("none", "daily", "weekly"):
        raise studio.Failure("Ricorrenza non valida.")
    updated["text"] = _text(updated["text"], "Testo")
    paused = _bool(data["paused"]) if "paused" in data else bool(updated.get("paused", False))
    changed_schedule = creating or any(updated[key] != item[key] for key in _SCHEDULE)
    if changed_schedule:
        updated.update(next_at=_first_at(updated, current), dismissed_at=None)
    elif item["paused"] and not paused and updated["recurrence"] != "none":
        updated["next_at"] = _occurrence_near(updated, current, after=True)
    updated["paused"] = paused
    if creating:
        count = db.execute("SELECT COUNT(*) FROM studio_automations WHERE owner=?", (owner,)).fetchone()[0]
        if count >= MAX_AUTOMATIONS:
            raise studio.Failure(f"Puoi salvare fino a {MAX_AUTOMATIONS} attività.", 409)
        updated["id"] = secrets.token_hex(16)
        updated["owner"] = owner
    if updated != item:
        updated["updated_at"] = _stamp(current)
        db.execute("""
            INSERT INTO studio_automations(
                owner,id,kind,text,scheduled_at,timezone,recurrence,paused,next_at,dismissed_at,updated_at)
            VALUES (:owner,:id,:kind,:text,:scheduled_at,:timezone,:recurrence,:paused,
                :next_at,:dismissed_at,:updated_at)
            ON CONFLICT(owner,id) DO UPDATE SET kind=excluded.kind,text=excluded.text,
                scheduled_at=excluded.scheduled_at,timezone=excluded.timezone,
                recurrence=excluded.recurrence,paused=excluded.paused,next_at=excluded.next_at,
                dismissed_at=excluded.dismissed_at,updated_at=excluded.updated_at
        """, updated)
    return _record(updated, _due(updated, current))


def _dismiss(db, item, data, current):
    if data.keys() != {"occurrence_at"}:
        raise studio.Failure("Occorrenza non valida.")
    requested = _occurrence_input(data["occurrence_at"])
    if requested == item["dismissed_at"]:
        return _record(item, _due(item, current))
    if requested != _due(item, current):
        raise studio.Failure("L’avviso è cambiato. Aggiorna le attività.", 409)
    next_at = None
    if item["recurrence"] != "none":
        next_at = _occurrence_near(item, requested, after=True)
    item.update(next_at=next_at, dismissed_at=requested, updated_at=_stamp(current))
    db.execute("""
        UPDATE studio_automations SET next_at=?,dismissed_at=?,updated_at=? WHERE owner=? AND id=?
    """, (next_at, requested, item["updated_at"], item["owner"], item["id"]))
    return _record(item)


def automations(store, owner, method="GET", ident=None, data=None, *, dismiss=False, clock=None):
    with store.connect(write=method != "GET") as db:
        current = int(time.time() if clock is None else clock())
        if method == "GET":
            return _list(db, owner, current)
        item = None
        if ident is not None:
            row = db.execute("SELECT * FROM studio_automations WHERE owner=? AND id=?",
                             (owner, ident)).fetchone()
            if row is None:
                raise studio.Failure("Attività non trovata.", 404)
            item = dict(row)
        if method == "DELETE":
            db.execute("DELETE FROM studio_automations WHERE owner=? AND id=?", (owner, ident))
            return {"ok": True}
        if dismiss:
            return _dismiss(db, item, data, current)
        return _change(db, owner, item, data, current)


def matches(path):
    return path in ("personal-context", "automations") or path.startswith("automations/")


async def dispatch(g, request, path, actor, cookie):
    method = request.method
    target, ident, dismiss = automations, None, False
    if path == "personal-context":
        target, allowed = personal_context, ("GET", "PUT", "DELETE")
    elif path == "automations":
        allowed = ("GET", "POST")
    else:
        match = _ITEM.fullmatch(path)
        if not match:
            raise studio.Failure("Percorso non trovato.", 404)
        ident, action = match.groups()
        dismiss = action is not None
        allowed = ("POST",) if dismiss else ("PATCH", "DELETE")
    if method not in allowed:
        raise studio.Failure("Metodo non consentito.", 405)
    data = await studio.read_object(request, MAX_REQUEST) if method in ("POST", "PUT", "PATCH") else None
    store = await asyncio.to_thread(studio.storage, os.getenv("STUDIO_DB"))
    if target is personal_context:
        return await asyncio.to_thread(target, store, actor["user_id"], method, data)
    return await asyncio.to_thread(target, store, actor["user_id"], method, ident, data, dismiss=dismiss)
