"""Synthetic fixtures only. Search and gateway transcription never contact a live model."""
import asyncio
import base64
import io
import json
import os
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs
import wave
import zipfile

import httpx

import studio_tools as tools


class Upload:
    def __init__(self, filename, data):
        self.filename = filename
        self.content = io.BytesIO(data)

    async def read(self, size):
        return self.content.read(size)


def wav():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(8000)
        file.writeframes(b"\0" * 160)
    return buf.getvalue()


def pdf(encrypt=False):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    pdf = PdfWriter()
    page = pdf.add_blank_page(150, 100)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    body = DecodedStreamObject()
    body.set_data(b"BT /F1 14 Tf 10 50 Td (Prova PDF) Tj ET")
    page[NameObject("/Contents")] = body
    if encrypt:
        pdf.encrypt("test-password")
    buf = io.BytesIO()
    pdf.write(buf)
    return buf.getvalue()


class Tools(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"CHAT_SEARXNG_URL": tools.SEARCH_URL, "CHAT_VISION_PROFILES": ""})
        env.start()
        self.addCleanup(env.stop)
        self.events = []
        self.transcribe = AsyncMock(return_value="Test trascritto")
        self.profile = {"id": "test", "audio_profiles": []}

    async def emit(self, event):
        self.events.append(event)

    async def prepare(self, files=(), text="Domanda", web=False):
        return await tools.prepare(text, list(files), web, self.profile, self.emit, self.transcribe)

    def test_capabilities_per_profile(self):
        self.profile["audio_profiles"] = [{"id": "asr", "max_parallel": 0}]
        self.assertEqual(tools.capabilities(self.profile), {
            "web": True, "audio": False, "vision": False, "max_files": 3, "max_bytes": 8388608,
            "video": False, "video_extensions": [], "max_video_bytes": 0,
            "extensions": ["txt", "md", "csv", "xlsx", "pdf", "docx"]})
        os.environ["CHAT_VISION_PROFILES"] = "test,another"
        self.assertIn("webp", tools.capabilities(self.profile)["extensions"])
        self.assertNotIn("webp", tools.capabilities({"id": "other"})["extensions"])
        for url in ("", "http://example.org/search", "http://127.0.0.1:1234/search?q=test"):
            os.environ["CHAT_SEARXNG_URL"] = url
            self.assertFalse(tools.capabilities(self.profile)["web"])

    async def test_plain_prompt_no_tools(self):
        with patch.object(tools, "_search", new_callable=AsyncMock) as search:
            parts = await self.prepare()
            self.assertEqual(parts, [{"type": "text", "text": "Domanda"}])
            self.assertEqual(self.events, [])
            search.assert_not_awaited()
            self.transcribe.assert_not_awaited()

    async def test_text_csv_and_partial(self):
        parts = await self.prepare([Upload("memo.MD", "# Città".encode("utf-16")),
                                    Upload("note.txt", b"b" * (tools.MAX_TEXT + 1)),
                                    Upload("dati.csv", b'nome;totale\n"due; tre";42\n')])
        self.assertIn("# Città", parts[1]["text"])
        self.assertEqual(parts[2]["text"].count("b" * tools.MAX_TEXT), 1)
        self.assertIn("due; tre\\t42", parts[3]["text"])
        self.assertEqual([e["kind"] for e in self.events], ["file", "tool", "result"] * 3)
        self.assertIn("parziale", self.events[5]["label"])

    async def test_office_visible_data(self):
        import docx
        import openpyxl
        word, excel = io.BytesIO(), io.BytesIO()
        d = docx.Document()
        d.add_paragraph("Testo sintetico")
        d.add_table(rows=1, cols=1).cell(0, 0).text = "Cella Word"
        d.save(word)
        x = openpyxl.Workbook()
        x.active.title = "Prospetto"
        x.active.append(["Esempio", 42, "=1+2"])
        x.create_sheet("Non esportare").sheet_state = "hidden"
        x.save(excel)
        parts = await self.prepare([Upload("demo.docx", word.getvalue()), Upload("demo.xlsx", excel.getvalue())])
        self.assertIn("Testo sintetico", parts[1]["text"])
        self.assertIn("Cella Word", parts[1]["text"])
        self.assertIn("Prospetto", parts[2]["text"])
        self.assertIn("Esempio\\t42", parts[2]["text"])
        self.assertNotIn("Non esportare", parts[2]["text"])
        self.assertNotIn("=1+2", parts[2]["text"])

    async def test_pdf_read_and_encrypted(self):
        parts = await self.prepare([Upload("demo.pdf", pdf())])
        self.assertIn("Pagina 1", parts[1]["text"])
        self.assertIn("Prova PDF", parts[1]["text"])
        with self.assertRaisesRegex(ValueError, "protetto"):
            await self.prepare([Upload("demo.pdf", pdf(True))])

    async def test_reject_unsafe_and_invalid_uploads(self):
        for name, data, message in (("../test.csv", b"a", "Nome file"), ("test.xlsm", b"a", "Formato"),
                                    ("test.txt", b"abc\0def", "binari"), ("test.md", b"", "vuoto"),
                                    ("test.pdf", b"NOT PDF", "danneggiato"), ("test.png", b"bad", "immagini"),
                                    ("test.wav", wav(), "profilo audio")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, message):
                await self.prepare([Upload(name, data)])
        self.transcribe.assert_not_awaited()

    async def test_limits_before_external_calls(self):
        self.profile["audio_profiles"] = [{"id": "asr", "max_parallel": 1}]
        with patch.object(tools, "_search", new_callable=AsyncMock) as search:
            with self.assertRaisesRegex(ValueError, "3 file"):
                await self.prepare([Upload("test.txt", b"a")] * 4, web=True)
            with self.assertRaisesRegex(ValueError, "8 MiB"):
                await self.prepare([Upload("demo.wav", wav()), Upload("test.txt", b"x" * tools.MAX_BYTES)], web=True)
            for question in ("  ", "x" * 501):
                with self.assertRaisesRegex(ValueError, "500"):
                    await self.prepare(text=question, web=True)
            with self.assertRaisesRegex(ValueError, "Scegli"):
                await self.prepare(web="0")
            search.assert_not_awaited()
            self.transcribe.assert_not_awaited()

    async def test_office_macro_and_row_cutoff(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("[Content_Types].xml", b"")
            archive.writestr("word/vbaProject.bin", b"dummy")
        with self.assertRaisesRegex(ValueError, "macro"):
            await self.prepare([Upload("macro.docx", buf.getvalue())])
        parts = await self.prepare([Upload("sample.csv", b"A,B\n" * 300 + b"END,C\n")])
        self.assertIn("parziale", parts[1]["text"])
        self.assertNotIn("END", parts[1]["text"])

    async def test_image_reencoded_without_metadata(self):
        from PIL import Image, PngImagePlugin
        self.profile["vision"] = True
        source = io.BytesIO()
        info = PngImagePlugin.PngInfo()
        info.add_text("note", "PRIVATE-METADATA")
        Image.new("RGBA", (1700, 60), (0, 0, 0, 0)).save(source, "PNG", pnginfo=info)
        parts = await self.prepare([Upload("test.png", source.getvalue())])
        self.assertEqual(parts[2]["type"], "image_url")
        prefix, payload = parts[2]["image_url"]["url"].split(",")
        self.assertEqual(prefix, "data:image/jpeg;base64")
        data = base64.b64decode(payload)
        self.assertNotIn(b"PRIVATE-METADATA", data)
        with Image.open(io.BytesIO(data)) as decoded:
            self.assertEqual(decoded.width, 1600)
            self.assertEqual(decoded.getpixel((0, 0)), (255, 255, 255))
        with self.assertRaisesRegex(ValueError, "danneggiato"):
            await self.prepare([Upload("test.jpg", source.getvalue())])

    async def test_audio_authorization_and_result(self):
        self.profile["audio_profiles"] = [{"id": "asr", "max_parallel": 1}]
        with self.assertRaisesRegex(ValueError, "Formato audio"):
            await self.prepare([Upload("demo.wav", b"not a wav file")])
        self.transcribe.assert_not_awaited()
        parts = await self.prepare([Upload("demo.wav", wav())])
        self.transcribe.assert_awaited_once_with("demo.wav", wav(), "audio/wav")
        self.assertIn("Test trascritto", parts[1]["text"])
        self.assertNotIn("RIFF", json.dumps(parts))
        self.transcribe.return_value = ""
        with self.assertRaisesRegex(ValueError, "parlato"):
            await self.prepare([Upload("demo.wav", wav())])

    def mock_search(self, handler):
        transport = httpx.MockTransport(handler)
        constructor = httpx.AsyncClient
        return patch.object(httpx, "AsyncClient", side_effect=lambda **kw: constructor(transport=transport, **kw))

    async def test_search_only_prompt_and_valid_sources(self):
        calls = []

        def upstream(req):
            calls.append(req)
            return httpx.Response(200, json={"results": [
                {"url": "javascript:alert(1)"}, {"url": "https://name:pass@example.com/"},
                {"url": "http://127.0.0.1:8090/"}, {"url": "http://[::1]/"}, {"url": "https://some.host\\@x.com"},
                {"url": "https://example.org", "title": "<b>Titolo</b>", "content": "A &amp; B"},
                {"url": "https://example.org", "title": "duplicato"}]})

        with self.mock_search(upstream):
            parts = await self.prepare([Upload("private.txt", b"Private file")], text="Esempio", web=True)
        self.assertEqual(len(calls), 1)
        self.assertEqual(str(calls[0].url), tools.SEARCH_URL)
        self.assertEqual(parse_qs(calls[0].content.decode()), {
            "q": ["Esempio"], "format": ["json"], "language": ["it-IT"], "safesearch": ["1"]})
        for header in ("cookie", "authorization", "referer"):
            self.assertNotIn(header, calls[0].headers)
        self.assertEqual(self.events[-2]["kind"], "search")
        self.assertEqual(self.events[-1], {"kind": "result", "label": "Titolo", "url": "https://example.org",
                                           "excerpt": "A & B", "full": False})
        self.assertIn("A & B", parts[-1]["text"])
        self.assertNotIn("duplicato", parts[-1]["text"])
        self.assertNotIn("javascript", parts[-1]["text"])

    async def test_search_errors_no_fallback_or_leak(self):
        for status, body, expected in ((200, b'{"results":[]}', "Nessuna fonte"),
                                       (200, b"private details", "non risponde"),
                                       (500, b"private details", "non risponde"),
                                       (200, b"x" * (tools.MAX_SEARCH_BYTES + 1), "non risponde")):
            with self.subTest(status=status), self.mock_search(lambda req: httpx.Response(status, content=body)):
                with self.assertRaisesRegex(ValueError, expected) as caught:
                    await self.prepare(web=True)
                self.assertNotIn("private details", str(caught.exception))

    async def test_cancel_stops_parser(self):
        started = asyncio.Event()
        child = unittest.mock.Mock(returncode=None)
        child.wait = AsyncMock()
        child.stdout.read = AsyncMock(return_value=b'')

        async def running(data):
            started.set()
            await asyncio.Future()

        child.communicate = running
        with patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=child)):
            task = asyncio.create_task(self.prepare([Upload("test.txt", b"a")]))
            await started.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        child.kill.assert_called_once()
        child.stdout.read.assert_awaited_once()
        child.wait.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
