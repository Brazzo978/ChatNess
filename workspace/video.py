"""Contact sheet for a single upload. Runs only inside the disposable offline guest."""
import json
import math
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

MAX_FRAMES = 16
MAX_DURATION_MS = 6 * 3600 * 1000
# No playlist, image-sequence, network or pipe inputs. The guest has no network device.
_INPUT = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm,avi",
          "-max_alloc", "134217728", "-threads", "2"]


class Problem(ValueError):
    pass


def _probe(source):
    raw = subprocess.run(
        ["ffprobe", "-v", "error", *_INPUT, "-select_streams", "V:0", "-show_entries",
         "stream=width,height,duration,sample_aspect_ratio:stream_side_data=rotation:format=duration",
         "-of", "json", str(source)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=8, check=True)
    data = json.loads(raw.stdout)
    if not data.get("streams"):
        raise Problem("no_video")
    stream = data["streams"][0]
    width, height = stream["width"], stream["height"]
    if not (0 < width <= 8192 and 0 < height <= 8192 and width * height <= 9_000_000):
        raise Problem("resolution")
    seconds = float(stream.get("duration") or data["format"].get("duration") or 0)
    if not math.isfinite(seconds) or not 0 < seconds <= MAX_DURATION_MS / 1000:
        raise Problem("duration")
    sar = stream.get("sample_aspect_ratio", "1:1")
    x, y = map(int, sar.split(":")) if sar != "N/A" else (1, 1)
    aspect = width / height * (x / y if x > 0 and y > 0 else 1)
    rotation = next((r["rotation"] for r in stream.get("side_data_list", []) if "rotation" in r), 0)
    if abs(rotation) % 180 == 90:
        aspect = 1 / aspect
    elif rotation % 90:
        raise Problem("orientation")
    return max(1, round(seconds * 1000)), aspect


def _schedule(duration, requested):
    if requested and not 250 <= requested <= MAX_DURATION_MS:
        raise Problem("interval")
    # Keep the whole timeline even when the requested sampling is too dense.
    step = requested or math.ceil(duration / (12 * 250)) * 250
    capped = step * MAX_FRAMES < duration
    if capped:
        step = math.ceil(duration / MAX_FRAMES)
    return range(0, duration, step), capped


def _layout(count, aspect):
    ratio = max(0.52, min(2.4, aspect))
    def score(cols):
        rows = math.ceil(count / cols)
        return abs(math.log(cols / rows * ratio / 1.38)) + 1.6 * (cols * rows - count) / count
    cols = min(range(1, min(6, count) + 1), key=score)
    rows = math.ceil(count / cols)
    width = min(600, 1920 // cols - 12, int(ratio * min(510, 1920 // rows - 50)))
    height = round(width / ratio)
    return cols, width, height


def _frame(source, directory, at, size, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise Problem("timeout")
    # Accurate input seek plus preserved PTS yields the actual presentation time,
    # including variable-rate sources. FFmpeg applies the display matrix before scale.
    pattern = directory / "frame-%d.png"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-copyts", "-start_at_zero",
                    "-ss", f"{at/1000:.3f}", *_INPUT, "-i", str(source), "-map", "0:V:0",
                    "-an", "-sn", "-dn", "-vf", f"scale={size[0]}:{size[1]}:flags=bicubic,setsar=1",
                    "-frames:v", "1", "-fps_mode", "passthrough", "-enc_time_base", "1:1000",
                    "-threads", "1", "-c:v", "png", "-frame_pts", "1", "-f", "image2", str(pattern)],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=True, timeout=min(remaining, 12))
    image_path = next(directory.glob("frame-*.png"), None)
    if image_path is None:
        return None
    pts = int(image_path.stem.removeprefix("frame-"))
    with Image.open(image_path) as image:
        if image.size != size:
            raise Problem("resolution")
        frame = image.convert("RGB")
    image_path.unlink()
    return pts, frame


def _font(size):
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        # The workspace also ships Matplotlib's bundled fonts.
        from importlib.util import find_spec
        spec = find_spec("matplotlib")
        if spec and spec.origin:
            path = Path(spec.origin).parent / "mpl-data/fonts/ttf/DejaVuSans-Bold.ttf"
            if path.is_file():
                return ImageFont.truetype(str(path), size)
        return ImageFont.load_default(size=size)


def _clock(ms):
    minutes, s = divmod(ms // 1000, 60)
    h, m = divmod(minutes, 60)
    return (f"{h:02d}:" if h else "") + f"{m:02d}:{s:02d}" + (f".{ms%1000:03d}" if ms % 1000 else "")


def _mosaic(frames, output, cols, width, height):
    gap, bar = 8, 39
    rows = math.ceil(len(frames) / cols)
    board = Image.new("RGB", ((width + gap) * cols + gap, (height + bar + gap) * rows + gap), "#0e1212")
    draw = ImageDraw.Draw(board)
    font = _font(min(23, (width - 18) // 11))
    for index, (pts, frame) in enumerate(frames):
        x = gap + (index % cols) * (width + gap)
        y = gap + (index // cols) * (height + bar + gap)
        board.paste(frame, (x + (width-frame.width)//2, y + (height-frame.height)//2))
        top = y + height
        draw.rectangle((x, top, x + width - 1, top + bar - 1), fill="#202c2b")
        draw.text((x+10, top+bar//2), f"{index+1:02d}", font=font, anchor="lm", fill="#b9ef91")
        draw.text((x+width-10, top+bar//2), _clock(pts), font=font, anchor="rm", fill="#ffffff")
    board.save(output, "JPEG", quality=91, subsampling=0)


def extract(source, output, requested):
    deadline = time.monotonic() + 72
    duration, aspect = _probe(source)
    targets, capped = _schedule(duration, requested)
    cols, width, height = _layout(len(targets), aspect)
    size = max(1, min(width, round(height*aspect))), max(1, min(height, round(width/aspect)))
    frames = []
    with tempfile.TemporaryDirectory() as work:
        for at in targets:
            sample = _frame(source, Path(work), at, size, deadline)
            if sample and 0 <= sample[0] <= duration and (not frames or sample[0] > frames[-1][0]):
                frames.append(sample)
    if not frames:
        raise Problem("decode")
    _mosaic(frames, output, min(cols, len(frames)), width, height)
    return {"duration": duration / 1000, "step": targets.step / 1000, "capped": capped,
            "frames": len(frames), "timestamps": [pts / 1000 for pts, _ in frames]}


def main():
    source = Path("source.video")
    try:
        requested = int(Path("interval.txt").read_text("ascii"))
        result = extract(source, Path("mosaic.jpg"), requested)
    except Problem as exc:
        result = {"error": str(exc)}
    except subprocess.TimeoutExpired:
        result = {"error": "timeout"}
    except FileNotFoundError:
        result = {"error": "unavailable"}
    except (OSError, ValueError, OverflowError, TypeError, KeyError, subprocess.CalledProcessError):
        result = {"error": "decode"}
    finally:
        source.unlink(missing_ok=True)
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
