import base64
import hashlib
import importlib.util
import io
from pathlib import Path
import struct
import tempfile
import types
import unittest
from unittest.mock import patch
import wave
import zipfile

from docx import Document
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from pypdf import PdfWriter
from pypdf.errors import PdfReadError


WORKER_PATH = Path(__file__).resolve().parent / "workspace" / "worker.py"
SPEC = importlib.util.spec_from_file_location("guest_worker", WORKER_PATH)
worker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(worker)


def saved(save):
    buffer = io.BytesIO()
    save(buffer)
    return buffer.getvalue()


def archive(entries, compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as result:
        for name, content in entries.items():
            result.writestr(name, content)
    return buffer.getvalue()


def odf_fixture(extension, *, mimetype=True, broken_body=False):
    subtype, element = worker._ODF[extension]
    mime = f"application/vnd.oasis.opendocument.{subtype}"
    content = (f'<office:document-content xmlns:office="{worker._OFFICE_NS}">'
               f"<office:body><office:{element}/></office:body></office:document-content>")
    entries = {
        "content.xml": content[:-4] if broken_body else content,
        "META-INF/manifest.xml": (
            f'<m:manifest xmlns:m="{worker._MANIFEST_NS}">'
            f'<m:file-entry m:full-path="/" m:media-type="{mime}"/>'
            '<m:file-entry m:full-path="content.xml" m:media-type="text/xml"/></m:manifest>'
        ),
    }
    if mimetype:
        entries["mimetype"] = mime
    return archive(entries)


class Formats(unittest.TestCase):
    def test_ooxml_checks_real_packages_and_their_declared_type(self):
        sheet = Workbook()
        sheet.active["A1"] = "Dati"
        doc = Document()
        doc.add_paragraph("Testo")
        deck = Presentation()
        deck.slides.add_slide(deck.slide_layouts[0])
        for extension, document in (("xlsx", sheet), ("docx", doc), ("pptx", deck)):
            data = saved(document.save)
            with self.subTest(extension=extension):
                worker._validate_bytes(data, extension)
                with self.assertRaises((ValueError, zipfile.BadZipFile)):
                    worker._validate_bytes(data[:-20], extension)
                with self.assertRaises((KeyError, ValueError)):
                    worker._validate_bytes(archive({"text.txt": "not an Office document"}), extension)
                wrong = "xlsx" if extension != "xlsx" else "docx"
                with self.assertRaises(ValueError):
                    worker._validate_bytes(data, wrong)

    def test_odf_requires_consistent_mime_and_body(self):
        for extension in ("odt", "ods", "odp", "odg"):
            with self.subTest(extension=extension):
                worker._validate_bytes(odf_fixture(extension), extension)
                worker._validate_bytes(odf_fixture(extension, mimetype=False), extension)
                with self.assertRaises(worker.ElementTree.ParseError):
                    worker._validate_bytes(odf_fixture(extension, broken_body=True), extension)
        with self.assertRaises(ValueError):
            worker._validate_bytes(odf_fixture("ods"), "odt")

    def test_zip_checks_payload_crc_within_budget_and_never_opens_large_members(self):
        payload = b"fixture with a CRC"
        valid = archive({"input.txt": payload}, zipfile.ZIP_STORED)
        worker._validate_bytes(valid, "zip")
        worker._validate_bytes(archive({}), "zip")

        corrupt = valid.replace(payload, b"x" * len(payload))
        with self.assertRaises(zipfile.BadZipFile):
            worker._validate_bytes(corrupt, "zip")
        with self.assertRaises(zipfile.BadZipFile):
            worker._validate_bytes(valid[:-12], "zip")
        with (
            patch.object(worker, "_ZIP_CRC_BYTES", len(payload) - 1),
            patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("archive expanded")),
        ):
            worker._validate_bytes(valid, "zip")
            malformed = bytearray(valid)
            struct.pack_into("<H", malformed, 28, 65535)
            with self.assertRaises(ValueError):
                worker._validate_bytes(malformed, "zip")

    def test_pdf_raster_and_structured_text(self):
        document = PdfWriter()
        document.add_blank_page(width=200, height=100)
        pdf = saved(document.write)
        worker._validate_bytes(pdf, "pdf")
        with self.assertRaises(PdfReadError):
            worker._validate_bytes(b"%PDF-1.7\nFake\n%%EOF\n", "pdf")
        for extension, raster in (("png", "PNG"), ("jpg", "JPEG"), ("gif", "GIF")):
            data = saved(lambda output: Image.new("RGB", (4, 3), "red").save(output, raster))
            worker._validate_bytes(data, extension)
            with self.assertRaises((OSError, ValueError, SyntaxError)):
                worker._validate_bytes(data[:15], extension)
        worker._validate_bytes("titolo,quantità\r\nProva,1".encode("utf-16"), "csv")
        worker._validate_bytes(b'{"file":"local"}\n{"ready":true}\n', "jsonl")
        worker._validate_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>', "svg")
        for extension, data in (("json", b"{"), ("jsonl", b'{"ok":1}\nunquoted'),
                                ("csv", b"\x00\xff"), ("svg", b"<html/>"), ("rtf", b"plain text")):
            with self.subTest(extension=extension), self.assertRaises(ValueError):
                worker._validate_bytes(data, extension)

    def test_wave_requires_a_complete_container_and_accepts_odd_pcm_sizes(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as track:
            track.setnchannels(1)
            track.setsampwidth(1)
            track.setframerate(8000)
            track.writeframes(b"abc")
        data = buffer.getvalue()
        worker._validate_bytes(data, "wav")
        with self.assertRaises(ValueError):
            worker._validate_bytes(data[:-1], "wav")
        with self.assertRaises(ValueError):
            worker._validate_bytes(b"RIFF\x04\x00\x00\x00WAVE", "wav")


class Selection(unittest.TestCase):
    def test_only_new_deliverable_files_are_checked(self):
        seen = []

        def verify(name, extension, content, deadline):
            seen.append((name, extension, content))
            worker._validate_bytes(content, extension)

        with tempfile.TemporaryDirectory() as directory:
            location = Path(directory)
            unchanged = b"User-provided content is left intact even if it is mislabeled."
            fixture = {
                "~$verbale.docx": b"office lock",
                "ricerca.pkl": b"scratch data",
                "prova.pdf.tmp": b"partial download",
                ".cache.xlsx": b"hidden scratch data",
                "vuoto.pdf": b"",
                "allegato.pdf": unchanged,
                "risultato.CSV": b"A,B\n1,2\n",
            }
            for name, value in fixture.items():
                (location / name).write_bytes(value)
            (location / "sottocartella.docx").mkdir()
            with patch.object(worker, "DATA", location), patch.object(worker, "_validate_output", side_effect=verify), \
                    patch.object(worker.os, "O_NOFOLLOW", getattr(worker.os, "O_NOFOLLOW", 0), create=True), \
                    patch.object(worker.os, "O_NONBLOCK", getattr(worker.os, "O_NONBLOCK", 0), create=True):
                files = worker.result_files({"allegato.pdf": hashlib.sha256(unchanged).digest()})
        self.assertEqual(seen, [("risultato.CSV", "csv", b"A,B\n1,2\n")])
        self.assertEqual(files, [{"name": "risultato.CSV", "data": base64.b64encode(b"A,B\n1,2\n").decode()}])

    def test_guest_parser_failure_becomes_an_actionable_retry_message(self):
        deadline = worker.time.monotonic() + 8
        with patch.object(worker.subprocess, "run", return_value=types.SimpleNamespace(returncode=1)) as run:
            with self.assertRaisesRegex(ValueError, "bilancio.xlsx.*XLSX non valido o troncato"):
                worker._validate_output("bilancio.xlsx", "xlsx", b"broken", deadline)
        self.assertEqual(run.call_args.args[0][-2:], ["--validate", "xlsx"])
        self.assertEqual(run.call_args.kwargs["input"], b"broken")
        self.assertIs(run.call_args.kwargs["preexec_fn"], worker.limits)


if __name__ == "__main__":
    unittest.main()
