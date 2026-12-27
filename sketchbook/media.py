from __future__ import annotations

import io
import json
import math
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat, ImageOps

from .errors import AppError
from .models import Rectangle
from .store import ProjectStore, canonical, digest

Image.MAX_IMAGE_PIXELS = 16_000_000
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_MEDIA_BYTES = 256 * 1024 * 1024
MAX_FRAMES = 600


def png_bytes(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=False)
    return output.getvalue()


def read_image(data: bytes) -> Image.Image:
    if len(data) > MAX_IMAGE_BYTES:
        raise AppError("Image exceeds the 32 MiB limit.")
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.format not in {"PNG", "JPEG", "WEBP"}:
                raise AppError("Use a PNG, JPEG, or WebP image. SVG and active content are not accepted.")
            if source.width * source.height > 16_000_000 or max(source.size) > 8192:
                raise AppError("Image dimensions exceed the supported limit.")
            source.load()
            return ImageOps.exif_transpose(source).convert("RGBA")
    except AppError:
        raise
    except Exception as error:
        raise AppError("The image could not be decoded safely.") from error


def normalize_image(data: bytes) -> bytes:
    image = read_image(data)
    image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    return png_bytes(image)


def executable(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise AppError(f"{Path(name).name} was not found. Configure the media tools in Settings.", "tool_missing", 409)
    return path


def run_media(command: list[str], timeout: int = 120) -> bytes:
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout, check=False,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as error:
        raise AppError("The media operation exceeded its time limit. Your source is unchanged.", "media_timeout") from error
    except OSError as error:
        raise AppError("Unable to start the configured media tool.", "tool_failed") from error
    if result.returncode:
        # ffmpeg output can contain local paths; keep UI errors and logs sanitized.
        raise AppError("Media processing failed. Check that the input and selected encoder are supported.", "media_failed")
    return result.stdout


def decode_video(data: bytes, fps: int, cadence: int, ffmpeg: str, ffprobe: str) -> tuple[list[bytes], list[int], dict]:
    if len(data) > MAX_MEDIA_BYTES:
        raise AppError("Video exceeds the 256 MiB limit.")
    if fps < 4 or fps > 60 or cadence < 1 or cadence > fps or fps % cadence:
        raise AppError("Invalid frame rate or drawing cadence.")
    with tempfile.TemporaryDirectory(prefix="pskb-decode-") as temporary:
        folder = Path(temporary)
        source = folder / "source.mp4"
        source.write_bytes(data)
        raw = run_media([executable(ffprobe), "-v", "error", "-protocol_whitelist", "file,pipe", "-show_streams",
                         "-show_format", "-of", "json", str(source)], 20)
        if len(raw) > 4_000_000:
            raise AppError("Unexpected media metadata size.")
        metadata = json.loads(raw)
        video = next((s for s in metadata.get("streams", []) if s.get("codec_type") == "video"), None)
        if video is None:
            raise AppError("The input has no video stream.")
        duration = float(metadata.get("format", {}).get("duration", video.get("duration", 0)))
        if not math.isfinite(duration) or duration <= 0 or duration > 15:
            raise AppError("Import a video of 15 seconds or less with valid timing.")
        if int(video.get("width", 0)) * int(video.get("height", 0)) > 16_000_000:
            raise AppError("Video dimensions exceed the decode limit.")
        total_ticks = max(1, round(duration * fps))
        total_drawings = math.ceil(total_ticks / (fps // cadence))
        if total_drawings > MAX_FRAMES:
            raise AppError("Too many frames for a single asset clip.")
        run_media([executable(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1",
                   "-protocol_whitelist", "file,pipe", "-i", str(source), "-an", "-sn",
                   "-vf", f"fps={cadence},scale=w='min(1024,iw)':h='min(1024,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                   "-frames:v", str(total_drawings), "-threads", "1", str(folder / "frame-%05d.png")])
        files = sorted(folder.glob("frame-*.png"))
        if not files:
            raise AppError("No frames were decoded.")
        images = [normalize_image(file.read_bytes()) for file in files]
        # An odd provider duration can leave a fractional final exposure. Preserve total ticks exactly.
        ticks = [fps // cadence] * len(images)
        ticks[-1] += total_ticks - sum(ticks)
        while ticks and ticks[-1] <= 0:
            ticks.pop()
            images.pop()
            if ticks:
                ticks[-1] += total_ticks - sum(ticks)
        if not images:
            raise AppError("The video is too short for the selected cadence.")
        return images, ticks, {"source_duration": duration, "duration_ticks": sum(ticks),
                               "source_dimensions": [video["width"], video["height"]],
                               "normalization": "constant cadence; no interpolation; maximum 1024 edge"}


def protect_outside(images: list[bytes], anchor: bytes, region: Rectangle) -> list[bytes]:
    original = read_image(anchor)
    result = []
    for data in images:
        image = read_image(data)
        base = original.resize(image.size, Image.Resampling.LANCZOS)
        width, height = image.size
        box = (round(region.x * width), round(region.y * height),
               round((region.x + region.width) * width), round((region.y + region.height) * height))
        base.paste(image.crop(box), box[:2])
        result.append(png_bytes(base))
    return result


def diagnostics(images: list[bytes]) -> dict:
    if not images:
        raise AppError("No images to evaluate.")
    # Pixel differences are diagnostics only, not identity recognition or scientific accuracy.
    small = [read_image(data).convert("RGB").resize((64, 64)) for data in images]
    differences = [sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / (3 * 255)
                   for a, b in zip(small[:-1], small[1:])]
    boundary = sum(ImageStat.Stat(ImageChops.difference(small[0], small[-1])).mean) / (3 * 255)
    warnings = []
    if differences and max(differences) < 0.0001:
        warnings.append("No visible motion detected; identical frames do not prove instruction completion.")
    if boundary > 0.08:
        warnings.append("The first and last drawings differ noticeably. Review the loop seam.")
    if differences and max(differences) > 0.20:
        warnings.append("A large adjacent-frame change may indicate a cut or drift.")
    return {"method": "mean RGB difference at 64×64", "adjacent_change": differences,
            "loop_difference": boundary, "warnings": warnings,
            "identity_review": "human_required", "motion_review": "human_required"}


def deterministic_zip(files: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(2024, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, files[name])
    return output.getvalue()


def frames_zip(store: ProjectStore, clip: dict) -> bytes:
    files = {f"frames/{i:05d}.png": store.media(frame["hash"])[0] for i, frame in enumerate(clip["frames"])}
    files["timing.json"] = canonical({"fps": clip["fps"], "frames": clip["frames"]}).encode()
    return deterministic_zip(files)


def contact_sheet(store: ProjectStore, clip: dict) -> bytes:
    frames = clip["frames"]
    selected = list(range(0, len(frames), max(1, math.ceil(len(frames) / 36))))
    width, height, columns = 240, 210, 4
    sheet = Image.new("RGB", (width * columns, height * math.ceil(len(selected) / columns)), "#f5f3ed")
    draw = ImageDraw.Draw(sheet)
    for index, frame_index in enumerate(selected):
        image = read_image(store.media(frames[frame_index]["hash"])[0])
        image.thumbnail((220, 174))
        x = (index % columns) * width + 10
        y = (index // columns) * height + 10
        sheet.paste(image, (x, y), image)
        draw.text((x, y + 180), f"Frame {frame_index + 1} | hold {frames[frame_index]['ticks']}", fill="#272b29")
    return png_bytes(sheet)


def encode_clip(store: ProjectStore, clip: dict, kind: str, ffmpeg: str, ffprobe: str) -> tuple[bytes, dict]:
    if kind not in {"mp4", "webm", "gif"}:
        raise AppError("Choose MP4, WebM, GIF, PNG sequence, or contact sheet.")
    total = sum(frame["ticks"] for frame in clip["frames"])
    if total > 3600:
        raise AppError("Export exceeds the 3,600-frame limit. Reduce holds.")
    with tempfile.TemporaryDirectory(prefix="pskb-export-") as temporary:
        folder = Path(temporary)
        cursor = 0
        for frame in clip["frames"]:
            image = read_image(store.media(frame["hash"])[0])
            # Standalone video export deliberately uses white paper. Package/PNG preserve alpha.
            matte = Image.new("RGB", image.size, "white")
            matte.paste(image, mask=image.getchannel("A"))
            if matte.width % 2 or matte.height % 2:
                matte = matte.resize((matte.width + matte.width % 2, matte.height + matte.height % 2))
            data = png_bytes(matte)
            for _ in range(frame["ticks"]):
                (folder / f"frame-{cursor:06d}.png").write_bytes(data)
                cursor += 1
        target = folder / f"output.{kind}"
        cmd = [executable(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1",
               "-framerate", str(clip["fps"]), "-i", str(folder / "frame-%06d.png"), "-an", "-map_metadata", "-1"]
        if kind == "mp4":
            cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart"]
        elif kind == "webm":
            cmd += ["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p", "-crf", "28", "-b:v", "0"]
        else:
            cmd += ["-filter_complex", "[0:v]split[a][b];[a]palettegen[p];[b][p]paletteuse", "-loop", "0"]
        cmd += ["-threads", "1", "-filter_complex_threads", "1", "-y", str(target)]
        run_media(cmd, 180)
        raw = run_media([executable(ffprobe), "-v", "error", "-count_frames", "-show_streams", "-show_format",
                         "-of", "json", str(target)], 30)
        observed = json.loads(raw)
        video = next(s for s in observed["streams"] if s["codec_type"] == "video")
        actual_frames = int(video.get("nb_read_frames", 0))
        if kind != "gif" and actual_frames != total:
            raise AppError("Export verification found an unexpected frame count.", "export_verification")
        actual_duration = float(observed.get("format", {}).get("duration", 0))
        expected_duration = total / clip["fps"]
        if kind != "gif" and abs(actual_duration - expected_duration) > 1 / clip["fps"] + 0.01:
            raise AppError("Export verification found incorrect timing.", "export_verification")
        output = target.read_bytes()
        return output, {"format": kind, "expected_frames": total, "observed_frames": actual_frames,
                        "duration_seconds": actual_duration, "dimensions": [video["width"], video["height"]],
                        "sha256": digest(output), "matte": "white", "gif_timing_quantized": kind == "gif"}
