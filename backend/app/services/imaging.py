"""Image helpers: quality metrics, perceptual hash, safe crop/resize (never stretches the aspect ratio)."""
import io
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, ImageStat

Image.MAX_IMAGE_PIXELS = 80_000_000

PRESETS: dict[str, tuple[int, int]] = {
    "wide_16_9": (1920, 1080),
    "ogp_1200x630": (1200, 630),
    "square_1_1": (1080, 1080),
}
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def dhash(img: Image.Image) -> str:
    g = img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    px = g.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return f"{bits:016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def quality(img: Image.Image) -> tuple[float, float]:
    """(mean brightness 0-255, edge-energy sharpness score)."""
    g = ImageOps.contain(img.convert("L"), (480, 480))
    brightness = ImageStat.Stat(g).mean[0]
    sharpness = ImageStat.Stat(g.filter(ImageFilter.FIND_EDGES)).var[0]
    return brightness, sharpness


def is_poor(brightness: float, sharpness: float) -> bool:
    return brightness < 25 or brightness > 245 or sharpness < 15


def crop_to_aspect(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Centre-crop to the target aspect ratio, then downscale only (no upscaling, no stretching)."""
    w, h = img.size
    target = target_w / target_h
    if w / h > target:
        nw = round(h * target)
        left = (w - nw) // 2
        img = img.crop((left, 0, left + nw, h))
    else:
        nh = round(w / target)
        top = (h - nh) // 2
        img = img.crop((0, top, w, top + nh))
    if img.width > target_w:
        img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    return img


def save_image(img: Image.Image, dst: Path, fmt: str) -> None:
    if fmt == "JPEG":
        img.convert("RGB").save(dst, "JPEG", quality=90, optimize=True)
    elif fmt == "WEBP":
        img.save(dst, "WEBP", quality=88)
    else:
        img.save(dst, "PNG", optimize=True)


def open_bytes(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img.load()
    return img
