"""ImageGenerationProvider adapters. No real external API is wired: the service/pricing/data policy must be
approved first. The mock renders a local placeholder so the whole flow is testable without network access."""
import io
from dataclasses import dataclass
from typing import Protocol

from PIL import Image, ImageDraw

from app.core.config import get_settings


class ProviderRetryableError(Exception):
    """Failed before the request was accepted (safe to retry, nothing billed)."""


class ProviderOutcomeUnknown(Exception):
    """The request may have been processed/billed (e.g. timeout after send). Never auto-retried."""


class ProviderRejected(Exception):
    """Provider refused the request (policy, invalid input). Not billed, not retried."""


@dataclass
class GeneratedImage:
    data: bytes
    format: str  # "PNG" / "JPEG"
    actual_cost: float | None = None


class ImageGenerationProvider(Protocol):
    name: str
    model: str | None
    is_external: bool

    def native_size(self, target_w: int, target_h: int) -> tuple[int, int]: ...
    def generate(self, prompt: str, *, width: int, height: int, idempotency_key: str) -> GeneratedImage: ...


class MockImageProvider:
    name, model, is_external = "mock", "mock-image-1", False

    def native_size(self, target_w, target_h):
        return (1536, 1024) if target_w > target_h else (1024, 1024)  # mimics APIs with fixed sizes

    def generate(self, prompt, *, width, height, idempotency_key):
        seed = sum(idempotency_key.encode()) % 200
        img = Image.new("RGB", (width, height), (40 + seed % 60, 90 + seed % 100, 160))
        d = ImageDraw.Draw(img)
        for i in range(0, width, 64):
            d.line([(i, 0), (width - i, height)], fill=(255, 255, 255), width=2)
        d.rectangle([16, 16, width - 16, height - 16], outline=(255, 255, 255), width=6)
        d.text((40, 40), "MOCK AI IMAGE (not a real photo)", fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return GeneratedImage(buf.getvalue(), "PNG", actual_cost=0.0)


_PROVIDERS: dict[str, type] = {"mock": MockImageProvider}


def get_image_provider() -> ImageGenerationProvider | None:
    cls = _PROVIDERS.get(get_settings().image_generation_provider)
    return cls() if cls else None
