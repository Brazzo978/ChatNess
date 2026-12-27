"""PID 1 of a disposable guest. All paths here are inside the VM."""
import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from urllib.parse import unquote
from xml.etree import ElementTree
import zipfile

MIB = 1024**2
DATA = Path("/mnt/data")
# Keep the guest's output selection aligned with studio_artifacts._EXTENSIONS.
_OUTPUT_EXT = set("""
    avif bmp css csv docx gif htm html ico ics ipynb jpeg jpg js json jsonl m4a md mjs
    mp3 mp4 odg odp ods odt ogg pdf png pptx py rtf srt svg tif tiff toml tsv txt
    wav webm webp xlsx xml yaml yml zip
""".split())
_TEXT_EXT = set("css csv htm html ics js md mjs py rtf srt toml tsv txt yaml yml".split())
_RASTER = {"avif": "AVIF", "bmp": "BMP", "gif": "GIF", "ico": "ICO", "jpeg": "JPEG",
           "jpg": "JPEG", "png": "PNG", "tif": "TIFF", "tiff": "TIFF", "webp": "WEBP"}
_OOXML = {
    "docx": ("wordprocessingml.document", "wordprocessingml", "document"),
    "pptx": ("presentationml.presentation", "presentationml", "presentation"),
    "xlsx": ("spreadsheetml.sheet", "spreadsheetml", "workbook"),
}
_ODF = {"odg": ("graphics", "drawing"), "odp": ("presentation", "presentation"),
        "ods": ("spreadsheet", "spreadsheet"), "odt": ("text", "text")}
_CHECKED = (_TEXT_EXT | _RASTER.keys() | _OOXML.keys() | _ODF.keys()
            | {"ipynb", "json", "jsonl", "m4a", "mp4", "pdf", "svg", "wav", "xml", "zip"})
_PACKAGE = "http://schemas.openxmlformats.org/package/2006/"
_OFFICE_NS = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_MANIFEST_NS = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
_XML_BYTES = 4 * MIB
_ZIP_CRC_BYTES = 24 * MIB
_ZIP_CRC_METHODS = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
_RESERVED_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\Z", re.I)


def send(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",",":")).encode()
    for part in (struct.pack(">I",len(raw)),raw):
        view = memoryview(part)
        while view:
            written = os.write(PORT,view[:65536])
            if not written:
                raise BrokenPipeError()
            view = view[written:]


def receive():
    def read(n):
        buf=bytearray()
        while len(buf)<n:
            piece=os.read(PORT,min(n-len(buf),65536))
            if not piece:
                raise EOFError
            buf.extend(piece)
        return buf
    n,=struct.unpack(">I",read(4))
    if n>40*MIB:
        raise ValueError
    return json.loads(read(n))


def broker(conn):
    try:
        for i in range(12):
            b=conn.recv(1)
            if not b:
                break
            send({"kind":"fetch","index":b[0]})
            msg=receive()
            raw=base64.b64decode(msg["data"],validate=True)
            conn.sendall(struct.pack(">I",len(raw)))
            if raw:
                conn.sendall(raw)
    except (OSError,ValueError,KeyError,EOFError):
        pass
    finally:
        conn.close()


def limits(render=False):
    import resource

    for item,n in (
        (resource.RLIMIT_NPROC,240 if render else 88), (resource.RLIMIT_CPU,75),
        (resource.RLIMIT_NOFILE,256), (resource.RLIMIT_CORE,0),
        (resource.RLIMIT_FSIZE,48*MIB),
    ):
        resource.setrlimit(item,(n,n))
    import ctypes
    if ctypes.CDLL(None).prctl(38,1,0,0,0): # PR_SET_NO_NEW_PRIVS
        os._exit(121)
    os.setgroups([])
    os.setgid(1000)
    os.setuid(1000)


def _output_suffix(name):
    normalized = unicodedata.normalize("NFKC", name).casefold()
    if (normalized.startswith((".", "~$")) or normalized != normalized.strip()
            or any(c in '/\\<>:"|?*' or unicodedata.category(c).startswith("C") for c in normalized)
            or _RESERVED_NAME.fullmatch(normalized.partition(".")[0].rstrip())
            or len(name.encode("utf-8")) > 160):
        return None
    stem, dot, extension = name.rpartition(".")
    extension = extension.lower()
    return extension if stem and dot and extension in _OUTPUT_EXT else None


def _xml_part(archive, name, *, allow_large=False):
    info = archive.getinfo(name)
    if info.file_size <= _XML_BYTES:
        return ElementTree.fromstring(archive.read(info)), True
    if not allow_large:
        raise ValueError
    with archive.open(info) as member:
        parser = ElementTree.XMLPullParser(events=("start",))
        parser.feed(member.read(65536))
    return next(parser.read_events())[1], False


def _ooxml(archive, extension):
    content_name, family, root_name = _OOXML[extension]
    relationships, _ = _xml_part(archive, "_rels/.rels")
    if relationships.tag != f"{{{_PACKAGE}relationships}}Relationships":
        raise ValueError
    office_rel = {
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument",
    }
    main = [item.get("Target", "") for item in relationships
            if item.tag == f"{{{_PACKAGE}relationships}}Relationship" and item.get("Type") in office_rel
            and item.get("TargetMode", "Internal") == "Internal"]
    if len(main) != 1:
        raise ValueError
    part = main[0].removeprefix("/")
    decoded_part = unquote(part, errors="strict")
    if not decoded_part or any(p in ("", ".", "..") for p in decoded_part.split("/")) or any(
        char in decoded_part for char in "\\:?#"
    ):
        raise ValueError
    known_names = set(archive.namelist())
    part = part if part in known_names else decoded_part
    types, _ = _xml_part(archive, "[Content_Types].xml")
    content_ns = f"{{{_PACKAGE}content-types}}"
    if types.tag != content_ns + "Types":
        raise ValueError
    declared = next((node.get("ContentType") for node in types.findall(content_ns + "Override")
                     if unquote(node.get("PartName", "").removeprefix("/")) == decoded_part), None)
    if declared is None:
        declared = next((node.get("ContentType") for node in types.findall(content_ns + "Default")
                         if node.get("Extension", "").lower() == part.rsplit(".", 1)[-1].lower()), None)
    if declared != f"application/vnd.openxmlformats-officedocument.{content_name}.main+xml":
        raise ValueError
    root, complete = _xml_part(archive, part, allow_large=True)
    namespaces = (f"http://schemas.openxmlformats.org/{family}/2006/main",
                  f"http://purl.oclc.org/ooxml/{family}/main")
    if root.tag not in {f"{{{ns}}}{root_name}" for ns in namespaces}:
        raise ValueError
    required = {"docx": "body", "xlsx": "sheets"}.get(extension)
    if complete and required and root.find(root.tag.rsplit("}", 1)[0] + "}" + required) is None:
        raise ValueError


def _opendocument(archive, extension):
    subtype, body_name = _ODF[extension]
    expected_mime = f"application/vnd.oasis.opendocument.{subtype}"
    manifest, _ = _xml_part(archive, "META-INF/manifest.xml")
    manifest_ns = f"{{{_MANIFEST_NS}}}"
    if manifest.tag != manifest_ns + "manifest":
        raise ValueError
    media_type = next((node.get(manifest_ns + "media-type") for node in manifest
                       if node.get(manifest_ns + "full-path") == "/"), None)
    if "mimetype" in archive.namelist():
        mime = archive.getinfo("mimetype")
        if mime.file_size != len(expected_mime) or archive.read(mime) != expected_mime.encode():
            raise ValueError
    elif media_type != expected_mime:
        raise ValueError
    office_ns = f"{{{_OFFICE_NS}}}"
    root, complete = _xml_part(archive, "content.xml", allow_large=True)
    if (root.tag != office_ns + "document-content"
            or complete and root.find(f"{office_ns}body/{office_ns}{body_name}") is None):
        raise ValueError


def _zip(data, extension):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = sorted(archive.infolist(), key=lambda entry: entry.header_offset)
        if len(entries) > 40000:
            raise ValueError
        boundary = archive.start_dir
        for info in reversed(entries):
            offset = info.header_offset
            if offset < 0 or offset + 30 > boundary:
                raise ValueError
            signature, name_bytes, extra_bytes = struct.unpack_from("<4s22xHH", data, offset)
            if signature != b"PK\x03\x04" or offset + 30 + name_bytes + extra_bytes + info.compress_size > boundary:
                raise ValueError
            boundary = offset
        if extension in _OOXML:
            _ooxml(archive, extension)
        elif extension in _ODF:
            _opendocument(archive, extension)
        if sum(info.file_size for info in entries) <= _ZIP_CRC_BYTES:
            for info in entries:
                if not info.flag_bits & 1 and info.compress_type in _ZIP_CRC_METHODS:
                    with archive.open(info) as member:
                        while member.read(65536):
                            pass


def _pdf(data):
    from pypdf import PdfReader

    if not re.match(rb"%PDF-[12]\.\d(?:\r|\n)", data) or b"%%EOF" not in data[-1024:]:
        raise ValueError
    document = PdfReader(io.BytesIO(data))
    if not document.trailer.get("/Root"):
        raise ValueError
    if not document.is_encrypted:
        _ = len(document.pages)


def _isobmff(data, extension):
    # Container structure only. MP4/M4A may put metadata before or after media.
    offset = 0
    kinds = set()
    while offset < len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        header_bytes = 8
        if size == 1:
            size, = struct.unpack_from(">Q", data, offset + 8)
            header_bytes = 16
        elif size == 0:
            size = len(data) - offset
        if size < header_bytes or offset + size > len(data):
            raise ValueError
        if kind == b"ftyp" and size < header_bytes + 8:
            raise ValueError
        kinds.add(kind)
        offset += size
    required = {b"ftyp", b"meta"} if extension == "avif" else {b"moov", b"mdat"}
    if not required <= kinds:
        raise ValueError


def _raster(data, extension):
    from PIL import Image

    image_format = _RASTER[extension]
    Image.init()
    if image_format == "AVIF" and image_format not in Image.OPEN:
        _isobmff(data, extension)
        return
    if image_format == "JPEG" and b"\xff\xd9" not in data:
        raise ValueError
    if image_format == "GIF" and not data.rstrip(b"\0\r\n\t ").endswith(b";"):
        raise ValueError
    if image_format == "PNG" and not data.endswith(bytes.fromhex("0000000049454e44ae426082")):
        raise ValueError
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(io.BytesIO(data), formats=[image_format]) as image:
        width, height = image.size
        image.verify()
    if width * height <= 16_000_000:
        with Image.open(io.BytesIO(data), formats=[image_format]) as image:
            image.load()


def _text(data):
    for bom, encoding in ((b"\xff\xfe\0\0", "utf-32"), (b"\0\0\xfe\xff", "utf-32"),
                          (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            return data.decode(encoding)
    # Legacy encodings are common in CSV and plain text. Reject binary controls.
    if re.search(rb"[\x00-\x08\x0b\x0e-\x1f]", data):
        raise ValueError
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        return data.decode("latin-1")


def _wav(data):
    kind, length, marker = struct.unpack_from("<4sI4s", data)
    if marker != b"WAVE" or kind not in {b"RIFF", b"RIFX", b"RF64"}:
        raise ValueError
    endian = "big" if kind == b"RIFX" else "little"
    if kind == b"RIFX":
        length = int.from_bytes(data[4:8], endian)
    data_size = None
    if kind == b"RF64":
        if data[12:16] != b"ds64" or int.from_bytes(data[16:20], "little") < 28:
            raise ValueError
        length, data_size = struct.unpack_from("<QQ", data, 20)
    limit = length + 8
    if limit > len(data):
        raise ValueError
    offset = 12
    chunks = set()
    while offset < limit:
        tag = data[offset:offset + 4]
        size = int.from_bytes(data[offset + 4:offset + 8], endian)
        if tag == b"data" and size == 0xffffffff and data_size is not None:
            size = data_size
        end = offset + 8 + size
        if end > limit or tag == b"fmt " and size < 16:
            raise ValueError
        chunks.add(tag)
        offset = end + (size & 1) if end < limit else end
    if not {b"fmt ", b"data"} <= chunks:
        raise ValueError


def _invalid_json_constant(_):
    raise ValueError


def _validate_bytes(data, extension):
    if extension == "zip" or extension in _OOXML or extension in _ODF:
        _zip(data, extension)
    elif extension == "pdf":
        _pdf(data)
    elif extension in _RASTER:
        _raster(data, extension)
    elif extension in {"mp4", "m4a"}:
        _isobmff(data, extension)
    elif extension == "wav":
        _wav(data)
    elif extension == "rtf":
        if not data.lstrip().startswith(b"{\\rtf") or not data.rstrip().endswith(b"}"):
            raise ValueError
    elif extension in {"xml", "svg"}:
        root = ElementTree.fromstring(data)
        if extension == "svg" and root.tag not in {"svg", "{http://www.w3.org/2000/svg}svg"}:
            raise ValueError
    elif extension in {"json", "ipynb"}:
        parsed = json.loads(data, parse_constant=_invalid_json_constant)
        if extension == "ipynb" and (not isinstance(parsed, dict) or type(parsed.get("nbformat")) is not int
                                     or not isinstance(parsed.get("cells", parsed.get("worksheets")), list)):
            raise ValueError
    elif extension == "jsonl":
        for row in _text(data).split("\n"):
            if row.strip():
                json.loads(row, parse_constant=_invalid_json_constant)
    elif extension in _TEXT_EXT:
        _text(data)


def _validate_output(name, extension, content, deadline):
    if extension not in _CHECKED:
        return
    try:
        timeout = min(3, deadline - time.monotonic())
        if timeout <= 0:
            raise subprocess.TimeoutExpired("verifica", 0)
        result = subprocess.run(
            ["/opt/py/bin/python", "-IB", "/opt/strata/worker.py", "--validate", extension],
            input=content, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cwd="/tmp", env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/tmp/home"},
            preexec_fn=limits, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(f"{name}: verifica del formato troppo lenta. Riduci o semplifica il file.") from None
    if result.returncode:
        raise ValueError(f"{name}: contenuto {extension.upper()} non valido o troncato. "
                         "Rigenera il file nel formato richiesto e chiudilo prima di terminare.")


def result_files(before):
    files=[]
    total=0
    deadline = time.monotonic() + 8
    for p in sorted(DATA.iterdir()):
        extension = _output_suffix(p.name)
        if extension is None:
            continue
        st=p.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size==0:
            continue
        if st.st_size > 12*MIB and p.name not in before:
            raise ValueError("Un file supera il limite di 12 MiB.")
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("Tipo di file non supportato.")
            content=f.read((20 if p.name in before else 12)*MIB+1)
        if before.get(p.name)==hashlib.sha256(content).digest():
            continue
        if len(content)>12*MIB:
            raise ValueError("Un file supera il limite di 12 MiB.")
        total+=len(content)
        if total>20*MIB or len(files)>=6:
            raise ValueError("Raggruppa al massimo 6 file per un totale di 20 MiB.")
        _validate_output(p.name, extension, content, deadline)
        files.append(dict(name=p.name,data=base64.b64encode(content).decode()))
    return files


def render_page(req):
    # This branch never receives a user program, file or authenticated profile.
    valid = {"mode","url","html"} | ({"actions"} if req.get("actions") is True else set())
    if set(req)!=valid:
        raise ValueError
    Path("/run/render.json").write_text(json.dumps(req,ensure_ascii=False),encoding="utf-8")
    server,child=socket.socketpair()
    with server,child:
        server.settimeout(16)
        env=dict(PATH="/opt/py/bin:/usr/bin:/bin",HOME="/tmp/home",LANG="C.UTF-8",TZ="UTC",
                 STRATA_FD=str(child.fileno()),USER="worker")
        process=subprocess.Popen(["/opt/py/bin/python","-IB","/opt/strata/render.py"],cwd=DATA,
                env=env,pass_fds=(child.fileno(),),preexec_fn=lambda:limits(True),
                start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        child.close()
        try:
            with server.makefile("rb") as stream:
                for _ in range(16):
                    head=stream.read(4)
                    if len(head)!=4:
                        break
                    n,=struct.unpack(">I",head)
                    if not 0<n<=4*MIB:
                        break
                    msg=json.loads(stream.read(n))
                    if msg.get("kind")=="result":
                        send(msg)
                        return
                    if msg.get("kind") not in ("resource","offline"):
                        break
                    send(msg)
                    raw=json.dumps(receive(),separators=(",",":")).encode()
                    server.sendall(struct.pack(">I",len(raw))+raw)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid,signal.SIGKILL)
        send({"kind":"result","ok":False,"html":""})


def main():
    send({"kind":"ready","protocol":1})
    req=receive()
    if req.get("mode")=="render":
        return render_page(req)
    before={}
    for inp in req.get("files",[]):
        name=inp["name"]
        if name in before or not name or Path(name).name!=name or name.startswith("."):
            raise ValueError("Nome del file di ingresso non valido.")
        data=base64.b64decode(inp["data"],validate=True)
        target=DATA/name
        target.write_bytes(data)
        os.chown(target,1000,1000)
        before[name]=hashlib.sha256(data).digest()
    run=Path("/run/job.py")
    run.write_text(req["code"],encoding="utf-8")
    run.chmod(0o444)
    server,child=socket.socketpair()
    env=dict(PATH="/opt/py/bin:/usr/bin:/bin",HOME="/tmp/home",LANG="C.UTF-8",TZ="UTC",USER="worker",
             OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="2",NUMEXPR_NUM_THREADS="2",PYTHONDONTWRITEBYTECODE="1",
             PYTHONUNBUFFERED="1",MPLBACKEND="Agg",MPLCONFIGDIR="/tmp/home/.mpl",
             STRATA_INPUTS=json.dumps(list(before)), STRATA_SOURCES=json.dumps(req.get("sources",[])),
             STRATA_FD=str(child.fileno()))
    with tempfile.TemporaryFile(dir="/tmp") as log:
        process=subprocess.Popen(["/opt/py/bin/python","-IB",str(run)],cwd=DATA,
                start_new_session=True,pass_fds=(child.fileno(),),preexec_fn=limits,env=env,
                stdin=subprocess.DEVNULL,stdout=log,stderr=log)
        child.close()
        monitor=threading.Thread(target=broker,args=(server,),daemon=True)
        monitor.start()
        timeout=False
        try:
            status=process.wait(timeout=85)
        except subprocess.TimeoutExpired:
            timeout=True
            status=-1
        finally:
            # This VM has one job. Do not retain orphaned children or daemons.
            try:
                os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            while True:
                try:
                    if not os.waitpid(-1,os.WNOHANG)[0]:
                        break
                except ChildProcessError:
                    break
        monitor.join(timeout=19)
        if monitor.is_alive():
            raise SystemExit
        log.seek(max(0,log.seek(0,2)-8192))
        output=log.read(8192).decode("utf8","replace")
        result=dict(kind="result",ok=status==0,log=output[-4000:],files=[])
        if timeout:
            result["log"]="Il programma ha superato il limite di 85 secondi."
        if status==0:
            result["files"]=result_files(before)
        send(result)


def _guest_only():
    return Path("/opt/strata/boot").is_file() and "strata_guest=1" in Path("/proc/cmdline").read_text()


def _check_stdin(extension):
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (512 * MIB, 512 * MIB))
    data = sys.stdin.buffer.read(12 * MIB + 1)
    if not 0 < len(data) <= 12 * MIB or extension not in _CHECKED:
        raise ValueError
    _validate_bytes(data, extension)


if __name__=="__main__":
    if not _guest_only():
        raise SystemExit("Guest init only")
    if len(sys.argv) == 3 and sys.argv[1] == "--validate" and os.getuid() == 1000:
        try:
            _check_stdin(sys.argv[2])
        except Exception:
            raise SystemExit(1) from None
        raise SystemExit(0)
    if os.getpid() != 1:
        raise SystemExit("Guest init only")
    PORT = os.open(next(Path("/dev").glob("vport*p1")), os.O_RDWR)
    try:
        main()
    except Exception as exc:
        msg=str(exc) if isinstance(exc, ValueError) else "Esecuzione non riuscita."
        send(dict(kind="result",ok=False,log=msg[:300],files=[]))
    # Wait for the host to discard the entire guest after reading the last frame.
    time.sleep(20)
