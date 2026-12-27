"""Offline video tests. All FFmpeg inputs here are generated locally."""
import base64
import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import studio_video as video
import test_studio
from PIL import Image, ImageDraw, ImageFont

_GUEST_PATH = Path(__file__).resolve().parent / "workspace" / "video.py"
_SPEC = importlib.util.spec_from_file_location("guest_video", _GUEST_PATH)
guest = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(guest)
COLORS = ("#c53543", "#16705a", "#2358bc", "#8842ae")


def fixture(path, fps=4):
    """Eight seconds, four numbered scenes with a different shape and color."""
    frames = bytearray()
    for i, color in enumerate(COLORS):
        image = Image.new("RGB", (480, 270), color)
        draw = ImageDraw.Draw(image)
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", 104)
        except OSError:
            font = ImageFont.load_default(size=104)
        draw.text((120, 132), str(i+1), fill="white", anchor="mm", font=font)
        if i == 0:
            draw.ellipse((262, 65, 402, 205), fill="white")
        elif i == 1:
            draw.rectangle((262, 65, 402, 205), fill="white")
        elif i == 2:
            draw.polygon([(332, 57), (414, 205), (250, 205)], fill="white")
        else:
            draw.polygon([(332, 51), (416, 135), (332, 219), (248, 135)], fill="white")
        frames.extend(image.tobytes() * (fps * 2))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pixel_format", "rgb24",
                    "-video_size", "480x270", "-framerate", str(fps), "-i", "pipe:0",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(path)],
                   input=frames, check=True)


def result(meta=None, raw=None):
    if raw is None:
        data = io.BytesIO()
        Image.new("RGB", (24, 16), "blue").save(data, "JPEG")
        raw = data.getvalue()
    return {"ok": True, "log": json.dumps(meta or {"frames": 2, "step": 2, "duration": 4,
                                                   "timestamps": [0, 2], "capped": False}),
            "files": [{"name": "mosaic.jpg", "data": base64.b64encode(raw).decode("ascii")}]}


class Contract(unittest.IsolatedAsyncioTestCase):
    def test_intervals(self):
        for prompt, expected in (("Mostra il video", 0), ("Ogni 2 secondi", 2000),
                                 ("ogni 0,25 s.", 250), ("ogni 2.5sec", 2500),
                                 ("every 3 seconds", 3000), ("ogni 2 minuti", 120000),
                                 ("ogni un secondo", 1000), ("ogni 500 ms", 500)):
            self.assertEqual(video.interval_ms(prompt), expected)
        for text in ("ogni 0 secondi", "ogni 0,1 s", "ogni -1 sec", "ogni 500 minuti"):
            with self.assertRaisesRegex(ValueError, "intervallo"):
                video.interval_ms(text)

    def test_adaptive_even_and_bounded_schedule(self):
        for duration in [1, 200, 1950, 4182, 8000, 16000, 16001, 21234000]:
            for interval in [0, 250, 2000, 5000]:
                targets, capped = guest._schedule(duration, interval)
                self.assertEqual(targets[0], 0)
                self.assertLess(targets[-1], duration)
                self.assertLessEqual(duration - targets[-1], targets.step)
                self.assertLessEqual(len(targets), video.MAX_FRAMES if interval else 12)
                self.assertEqual(capped, bool(interval and interval*video.MAX_FRAMES < duration))
                if interval and not capped:
                    self.assertEqual(targets.step, interval)
        self.assertEqual(guest.MAX_FRAMES, video.MAX_FRAMES)

    async def test_only_model_sheet_and_text_no_source_filename_in_job_no_data_in_events(self):
        source = b"private bytes never in public events"
        async def run(job, handler):
            self.assertEqual(job["sources"], [])
            self.assertNotIn("sensitive", str(job))
            self.assertNotIn("prompt-token", str(job))
            self.assertEqual(job["code"], video._CODE)
            self.assertEqual([base64.b64decode(f["data"]) for f in job["files"]], [source, b"2000"])
            self.assertEqual(await handler({"kind": "fetch", "index": 0}), {"data": ""})
            return result()
        emit = AsyncMock()
        with patch.object(video.studio_vm, "run", run):
            parts = await video.prepare("sensitive.mp4", source, "prompt-token ogni 2 secondi", emit)
        self.assertEqual([p["type"] for p in parts], ["text", "image_url"])
        self.assertTrue(parts[0]["text"].startswith("\n\nMosaico video."))
        self.assertIn("senza audio", parts[0]["text"])
        self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertNotIn(base64.b64encode(source).decode(), repr(parts))
        events = [args.args[0] for args in emit.await_args_list]
        self.assertEqual(events[-1]["video"]["timestamps"], [0, 2])
        self.assertNotIn("base64", repr(events))
        self.assertNotIn("image_url", repr(events))

    async def test_rejects_bad_data_and_unavailable_vm_without_exposing_logs(self):
        with patch.object(video.studio_vm, "run", AsyncMock(side_effect=RuntimeError("private path"))) as run:
            for data in (b"", b"x" * (video.MAX_BYTES+1)):
                with self.assertRaisesRegex(ValueError, "20 MiB"):
                    await video.prepare("video.mp4", data, "", AsyncMock())
            run.assert_not_called()
            with self.assertRaisesRegex(ValueError, "non disponibile"):
                await video.prepare("video.mp4", b"x", "", AsyncMock())
        meta = json.loads(result()["log"])
        for bad in [{"ok": False, "log": "private path"}, result({"error": "/private/path"}),
                    result({**meta, "timestamps": [0, -1]}), result({**meta, "timestamps": [0, 0]}),
                    result({**meta, "step": float("inf")}), result({**meta, "file": "extra"}),
                    result({**meta, "frames": True}), result(raw=b"fake jpg"), {**result(), "files": []}]:
            with self.assertRaises(ValueError) as err:
                video._read(bad)
            self.assertNotIn("private", str(err.exception))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
class RealVideo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "scene.mp4"
        self.output = Path(tmp.name) / "mosaic.jpg"
        fixture(self.source)

    def test_order_timestamps_and_colours(self):
        data = guest.extract(self.source, self.output, 2000)
        self.assertEqual(data, {"frames": 4, "step": 2, "duration": 8, "capped": False,
                                "timestamps": [0, 2, 4, 6]})
        with Image.open(self.output) as sheet:
            self.assertEqual(sheet.format, "JPEG")
            image = sheet.convert("RGB")
            for i, color in enumerate(COLORS):
                pixel = image.getpixel((30 + i % 2 * image.width // 2, 30 + i // 2 * image.height // 2))
                expected = bytes.fromhex(color[1:])
                self.assertLess(max(abs(a-b) for a, b in zip(pixel, expected)), 15)

    def test_sparse_frame_rate_actual_times_and_no_duplicates(self):
        fixture(self.source, fps=1)
        data = guest.extract(self.source, self.output, 750)
        self.assertEqual(data["timestamps"], list(range(8)))

    def test_rotation_and_caps(self):
        rotated = self.source.with_name("portrait.mp4")
        # New FFmpeg uses an input option, older versions use output metadata.
        command = ["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(self.source),
                   "-c", "copy", str(rotated)]
        if subprocess.run(command, stderr=subprocess.DEVNULL, check=False).returncode:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(self.source), "-c", "copy",
                            "-metadata:s:v:0", "rotate=90", str(rotated)], check=True)
        self.assertAlmostEqual(guest._probe(rotated)[1], 270 / 480)
        info = guest.extract(rotated, self.output, 250)
        self.assertTrue(info["capped"])
        self.assertEqual(info["timestamps"], [i/2 for i in range(16)])
        with Image.open(self.output) as sheet:
            self.assertLessEqual(max(sheet.size), 1930)

    def test_invalid_upload_fails(self):
        self.source.write_bytes(b"not a video")
        with self.assertRaises(subprocess.CalledProcessError):
            guest.extract(self.source, self.output, 1000)
        self.assertFalse(self.output.exists())


class VideoApi(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_studio.StudioTest.asyncSetUp
    upstream = test_studio.StudioTest.upstream
    api = test_studio.StudioTest.api
    new = test_studio.StudioTest.new
    ask = test_studio.StudioTest.ask

    async def test_video_only_model_image_private_get_retry_and_deletion(self):
        self.state["profiles"][0]["vision"] = True
        path = await self.new()
        data = b"private synthetic upload"
        request = {"text": (None, "Analizza ogni 2 secondi"), "request_id": (None, "test_upload"),
                   "files": ("scene.mp4", data, "video/mp4")}
        with (patch.object(video.studio_vm, "enabled", return_value=True),
              patch.object(video.studio_vm, "run", AsyncMock(return_value=result())) as run):
            sent = await self.api(path + "/send", "POST", files=request)
            self.assertEqual(sent.status_code, 200, sent.text)
            self.assertIn('"status":"done"', sent.text)
            run.assert_awaited_once()
            self.assertNotIn("base64", sent.text)
            history = await self.api(path)
            self.assertNotIn("base64", history.text)
            events = history.json()["messages"][-1]["events"]
            meta, = [e["video"] for e in events if "video" in e]
            self.assertEqual((meta["turn"], meta["n"]), ("test_upload", 1))
            parts = self.sent[-1][1]["messages"][-1]["content"]
            self.assertEqual([p["type"] for p in parts], ["text", "text", "image_url"])
            self.assertNotIn(base64.b64encode(data).decode(), repr(parts))
            jpg = base64.b64decode(parts[-1]["image_url"]["url"].split(",")[1])
            url = path + "/video/test_upload/1"
            image = await self.api(url, headers={"X-Strata-Chat": ""})
            self.assertEqual(image.status_code, 200, image.content[:100])
            self.assertEqual(image.headers["content-type"], "image/jpeg")
            self.assertEqual(image.content, jpg)
            self.assertEqual((await self.api(url, uid=2)).status_code, 404)
            self.assertEqual((await self.api(path + "/video/test_upload/2")).status_code, 404)
            self.assertEqual((await self.api(path + "/video/wrong_turn/1")).status_code, 404)
            retry = await self.ask(path, mode="retry", request_id="second_request")
            self.assertIn('"status":"done"', retry.text)
            run.assert_awaited_once()
            self.assertEqual((await self.api(url)).status_code, 404)
            new_url = path + "/video/second_request/1"
            self.assertEqual((await self.api(new_url)).content, jpg)
            self.assertEqual((await self.api(path, "DELETE")).status_code, 200)
            self.assertEqual((await self.api(new_url)).status_code, 404)


if __name__ == "__main__":
    unittest.main()
