"""Private downloadable workspace files, scoped to a verified chat owner."""

import hashlib
import re
import secrets
import time
import unicodedata

import studio_api

MIB = 1024 * 1024
MAX_FILE_BYTES = 12 * MIB
MAX_BATCH_BYTES = 20 * MIB
MAX_BATCH_FILES = 6
MAX_CHAT_FILES = 32
MAX_OWNER_BYTES = 128 * MIB
MAX_TOTAL_BYTES = 2048 * MIB
MAX_NAME_BYTES = 160
TTL_SECONDS = 24 * 60 * 60
LIVE_SECONDS = 45  # Same heartbeat window as Store.recover.

_EXTENSIONS = frozenset("""
    avif bmp css csv docx gif htm html ico ics ipynb jpeg jpg js json jsonl m4a md mjs
    mp3 mp4 odg odp ods odt ogg pdf png pptx py rtf srt svg tif tiff toml tsv txt
    wav webm webp xlsx xml yaml yml zip
""".split())
_IDENT = re.compile(r"[0-9a-f]{32}\Z")
_RESERVED_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\Z", re.I)
_PATH_CHARS = frozenset('/\\<>:"|?*')
_NATIVE_MAGIC = (
    b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
    b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca",
)
_LIVE_TURN = """
    SELECT 1 FROM turns
    WHERE turns.owner=scopes.owner AND turns.chat=scopes.chat
      AND turns.live=1 AND turns.beat>=?
"""


def initialize(db):
    with db.connect(write=True) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS studio_artifact_scopes(
                owner INTEGER NOT NULL,
                chat TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                PRIMARY KEY(owner,chat),
                FOREIGN KEY(owner,chat) REFERENCES chats(owner,id) ON DELETE CASCADE
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS studio_artifact_expiry
            ON studio_artifact_scopes(expires_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS studio_artifact_files(
                owner INTEGER NOT NULL,
                chat TEXT NOT NULL,
                id TEXT NOT NULL,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL,
                size INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                data BLOB NOT NULL,
                PRIMARY KEY(owner,chat,id),
                UNIQUE(owner,chat,name_key),
                FOREIGN KEY(owner,chat) REFERENCES studio_artifact_scopes(owner,chat) ON DELETE CASCADE
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS studio_artifact_sizes
            ON studio_artifact_files(owner,size)
        """)


def expires(db, now=None):
    """Delete inactive workspaces and return the number of files removed."""
    with db.connect(write=True) as conn:
        now = time.time() if now is None else now
        before = conn.total_changes
        scopes = conn.execute(f"""
            DELETE FROM studio_artifact_scopes AS scopes
            WHERE expires_at<=? AND NOT EXISTS ({_LIVE_TURN})
        """, (int(now), now - LIVE_SECONDS)).rowcount
        # SQLite's total_changes includes the files removed by the cascade.
        return conn.total_changes - before - scopes


def _name_key(name):
    return unicodedata.normalize("NFKC", name).casefold()


def _filename(name):
    if not isinstance(name, str) or not name or len(name) > MAX_NAME_BYTES:
        raise studio_api.Failure("Nome file non valido.")
    name = unicodedata.normalize("NFC", name)
    key = _name_key(name)
    if (key != key.strip() or key.startswith(".")
            or any(c in _PATH_CHARS or unicodedata.category(c).startswith("C") for c in key)
            or _RESERVED_NAME.fullmatch(key.partition(".")[0].rstrip())
            or len(name.encode("utf-8")) > MAX_NAME_BYTES):
        raise studio_api.Failure("Nome file non valido.")
    stem, dot, extension = name.rpartition(".")
    if not stem or not dot or extension.lower() not in _EXTENSIONS:
        raise studio_api.Failure("Formato file non supportato.", 415)
    return name


def _native_binary(data):
    if data.startswith(_NATIVE_MAGIC):
        return True
    if data.startswith(b"MZ") and len(data) >= 64:
        offset = int.from_bytes(data[60:64], "little")
        return data[offset:offset + 2] in (b"PE", b"LE", b"LX", b"NE")
    return False


def _batch(files):
    if len(files) > MAX_BATCH_FILES:
        raise studio_api.Failure("Puoi salvare fino a sei file alla volta.", 413)
    total = 0
    batch = []
    for name, data in files:
        name = _filename(name)
        if not isinstance(data, bytes):
            raise studio_api.Failure("Contenuto file non valido.")
        size = len(data)
        total += size
        if size > MAX_FILE_BYTES or total > MAX_BATCH_BYTES:
            raise studio_api.Failure("I file superano il limite di 12 MiB per file o 20 MiB per gruppo.", 413)
        if _native_binary(data):
            raise studio_api.Failure("Gli eseguibili nativi non sono supportati.", 415)
        batch.append((name, data, hashlib.sha256(data).hexdigest()))
    return batch, total


def _available_name(name, occupied):
    stem, _, extension = name.rpartition(".")
    seq = 2
    while _name_key(name) in occupied:
        suffix = f" ({seq}).{extension}"
        prefix = stem.encode("utf-8")[:MAX_NAME_BYTES - len(suffix)].decode("utf-8", "ignore")
        name = prefix.rstrip(" .") + suffix
        seq += 1
    occupied.add(_name_key(name))
    return name


def _renew(conn, key, now):
    row = conn.execute("""
        INSERT INTO studio_artifact_scopes(owner,chat,expires_at) VALUES (?,?,?)
        ON CONFLICT(owner,chat) DO UPDATE SET expires_at=max(expires_at,excluded.expires_at)
        RETURNING expires_at
    """, (*key, int(now) + TTL_SECONDS)).fetchone()
    return row["expires_at"]


def _current_expiry(conn, key, now):
    row = conn.execute(f"""
        SELECT expires_at FROM studio_artifact_scopes AS scopes
        WHERE owner=? AND chat=? AND (expires_at>? OR EXISTS ({_LIVE_TURN}))
    """, (*key, int(now), now - LIVE_SECONDS)).fetchone()
    return None if row is None else row["expires_at"]


def _metadata(row, expires_at):
    return {**dict(row), "expires_at": expires_at}


def store(db, key, token, files):
    """Write all outputs atomically, provided the same job still owns the live turn."""
    batch, total = _batch(files)
    with db.connect(write=True) as conn:
        db.find(conn, key)
        now = time.time()
        if not conn.execute("""
            SELECT 1 FROM turns WHERE owner=? AND chat=? AND token=?
            AND live=1 AND stop=0 AND beat>=?
        """, (*key, token, now - LIVE_SECONDS)).fetchone():
            raise studio_api.Failure("Il turno non è più attivo.", 409)
        if not batch:
            return []
        occupied = {row["name_key"] for row in conn.execute(
            "SELECT name_key FROM studio_artifact_files WHERE owner=? AND chat=?", key
        )}
        if len(occupied) + len(batch) > MAX_CHAT_FILES:
            raise studio_api.Failure("Questa chat può contenere fino a 32 file. Svuota lo spazio di lavoro.", 409)
        owner_bytes = conn.execute(
            "SELECT COALESCE(SUM(size),0) FROM studio_artifact_files WHERE owner=?", (key[0],)
        ).fetchone()[0]
        if owner_bytes + total > MAX_OWNER_BYTES:
            raise studio_api.Failure("Hai raggiunto il limite di 128 MiB dello spazio di lavoro.", 409)
        total_bytes = conn.execute("SELECT COALESCE(SUM(size),0) FROM studio_artifact_files").fetchone()[0]
        if total_bytes + total > MAX_TOTAL_BYTES:
            raise studio_api.Failure("Lo spazio di lavoro è pieno. Riprova più tardi.", 507)
        expires_at = _renew(conn, key, now)
        results = []
        for name, data, digest in batch:
            name = _available_name(name, occupied)
            ident = secrets.token_hex(16)
            size = len(data)
            conn.execute("""
                INSERT INTO studio_artifact_files(owner,chat,id,name,name_key,size,sha256,data)
                VALUES (?,?,?,?,?,?,?,?)
            """, (*key, ident, name, _name_key(name), size, digest, data))
            results.append({"id": ident, "name": name, "size": size, "expires_at": expires_at, "sha256": digest})
        return results


def list_files(db, key):
    with db.connect() as conn:
        db.find(conn, key)
        expires_at = _current_expiry(conn, key, time.time())
        if expires_at is None:
            return []
        return [_metadata(row, expires_at) for row in conn.execute("""
            SELECT id,name,size,sha256 FROM studio_artifact_files WHERE owner=? AND chat=? ORDER BY rowid
        """, key)]


def _file_metadata(conn, key, ident, expires_at):
    if expires_at is not None and isinstance(ident, str) and _IDENT.fullmatch(ident):
        row = conn.execute("""
            SELECT id,name,size,sha256 FROM studio_artifact_files WHERE owner=? AND chat=? AND id=?
        """, (*key, ident)).fetchone()
        if row is not None:
            return _metadata(row, expires_at)
    raise studio_api.Failure("File non trovato.", 404)


def _file_data(conn, key, ident):
    return conn.execute(
        "SELECT data FROM studio_artifact_files WHERE owner=? AND chat=? AND id=?", (*key, ident)
    ).fetchone()["data"]


def download(db, key, ident):
    with db.connect(write=True) as conn:
        db.find(conn, key)
        now = time.time()
        meta = _file_metadata(conn, key, ident, _current_expiry(conn, key, now))
        data = _file_data(conn, key, ident)
        meta["expires_at"] = _renew(conn, key, now)
        return meta, data


def inputs(db, key, ids):
    if len(ids) > MAX_BATCH_FILES:
        raise studio_api.Failure("Puoi usare fino a sei file alla volta.", 413)
    with db.connect(write=bool(ids)) as conn:
        db.find(conn, key)
        if not ids:
            return []
        now = time.time()
        expires_at = _current_expiry(conn, key, now)
        files = [_file_metadata(conn, key, ident, expires_at) for ident in ids]
        if len({file["id"] for file in files}) != len(files):
            raise studio_api.Failure("Lo stesso file è stato selezionato più volte.")
        if sum(file["size"] for file in files) > MAX_BATCH_BYTES:
            raise studio_api.Failure("I file selezionati superano il limite di 20 MiB.", 413)
        result = [(file["name"], _file_data(conn, key, file["id"])) for file in files]
        _renew(conn, key, now)
        return result


def clear(db, key):
    with db.connect(write=True) as conn:
        db.find(conn, key)
        if conn.execute("""
            SELECT 1 FROM turns WHERE owner=? AND chat=? AND live=1 AND beat>=?
        """, (*key, time.time() - LIVE_SECONDS)).fetchone():
            raise studio_api.Failure("Interrompi la generazione prima di svuotare lo spazio di lavoro.", 409)
        before = conn.total_changes
        scopes = conn.execute(
            "DELETE FROM studio_artifact_scopes WHERE owner=? AND chat=?", key
        ).rowcount
        return conn.total_changes - before - scopes
