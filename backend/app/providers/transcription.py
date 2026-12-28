"""TranscriptionProvider adapters. Local faster-whisper is the default; nothing leaves the server."""
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


@dataclass
class RecognizedSegment:
    start_ms: int
    end_ms: int
    text: str
    needs_review: bool = False  # unclear audio: flagged for a human, never guessed


class TranscriptionProvider(Protocol):
    name: str
    model: str | None
    is_external: bool

    def transcribe(self, audio: Path, *, duration_ms: int, language: str, hints: list[str],
                   cancel: threading.Event, progress: Callable[[float], None]) -> Iterator[RecognizedSegment]: ...


class MockTranscriptionProvider:
    """Deterministic provider for tests/CI and UI development. Never performs recognition."""
    name, model, is_external = "mock", "mock-1", False

    def transcribe(self, audio, *, duration_ms, language, hints, cancel, progress):
        step = 5000
        for i, start in enumerate(range(0, max(duration_ms, 1), step)):
            if cancel.is_set():
                return
            end = min(start + step, duration_ms)
            if end <= start:
                break
            progress(end / duration_ms)
            yield RecognizedSegment(start, end, f"テスト発話{i + 1}です。", needs_review=False)


class LocalWhisperProvider:
    name, is_external = "local_whisper", False
    _model_cache: dict[tuple, object] = {}

    def __init__(self):
        s = get_settings()
        self.model = s.whisper_model
        self._key = (s.whisper_model, s.whisper_device, s.whisper_compute_type)

    def _load(self):
        if self._key not in self._model_cache:
            try:
                from faster_whisper import WhisperModel
            except ImportError as e:
                raise RuntimeError("PROVIDER_NOT_INSTALLED") from e
            self._model_cache[self._key] = WhisperModel(self._key[0], device=self._key[1], compute_type=self._key[2])
        return self._model_cache[self._key]

    def transcribe(self, audio, *, duration_ms, language, hints, cancel, progress):
        model = self._load()
        # faster-whisper windows long audio internally and (with VAD) maps timestamps back to the original timeline.
        segments, _info = model.transcribe(
            _load_pcm16_mono(audio), language=language, vad_filter=True, condition_on_previous_text=False,
            initial_prompt=("、".join(hints)[:400] or None),
        )
        for seg in segments:
            if cancel.is_set():
                return
            text = seg.text.strip()
            if not text:
                continue
            unclear = seg.avg_logprob < -1.0 or seg.no_speech_prob > 0.6 or seg.compression_ratio > 2.4
            if duration_ms > 0:
                progress(min(1.0, seg.end * 1000 / duration_ms))
            yield RecognizedSegment(int(seg.start * 1000), int(seg.end * 1000), text, needs_review=unclear)


def _load_pcm16_mono(path: Path):
    """Read the 16 kHz mono PCM WAV produced by our own FFmpeg step into float32 samples.
    Passing samples (not a path) keeps recognition independent of the library's bundled media decoder."""
    import wave

    import numpy as np
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise RuntimeError("UNEXPECTED_AUDIO_FORMAT")
        pcm = w.readframes(w.getnframes())
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def get_transcription_provider(name: str | None = None) -> TranscriptionProvider:
    name = name or get_settings().transcription_provider
    if name == "mock":
        return MockTranscriptionProvider()
    if name == "local_whisper":
        return LocalWhisperProvider()
    # External speech APIs are an approved-later alternative; no adapter is wired until one is selected.
    raise RuntimeError("PROVIDER_NOT_CONFIGURED")
