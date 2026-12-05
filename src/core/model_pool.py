"""Thread-safe shared lifecycle cache for YOLO detectors and BioCLIP recognizers."""
from pathlib import Path
import threading

from src.core.detector import BirdDetector
from src.recognition.inference_local import LocalBirdRecognizer


def _normalize_model_key(model_path: str | Path) -> str:
    path = Path(model_path)
    return str(path.resolve()) if path.exists() else str(model_path)


class ModelPool:
    """Reuse heavy ML model instances across sequential web/culling/pipeline runs."""

    def __init__(self):
        self._lock = threading.Lock()
        self._detectors: dict[tuple[str, str], object] = {}
        self._recognizers: dict[tuple[str, str, str, str], object] = {}

    def get_detector(
        self,
        model_path: str | Path,
        *,
        confidence: float = 0.5,
        device: str = "auto",
        factory=None,
    ):
        key = (_normalize_model_key(model_path), str(device or "auto"))
        with self._lock:
            detector = self._detectors.get(key)
            if detector is None:
                builder = factory or BirdDetector
                detector = builder(str(model_path), confidence=confidence, device=device)
                self._detectors[key] = detector
            return detector

    def get_recognizer(
        self,
        model_name: str,
        *,
        device: str = "auto",
        hf_mirror: str | None = None,
        text_cache_dir: str | Path | None = None,
        factory=None,
    ):
        resolved_cache = str(Path(text_cache_dir).resolve()) if text_cache_dir else ""
        key = (
            str(model_name),
            str(device or "auto"),
            str(hf_mirror or ""),
            resolved_cache,
        )
        with self._lock:
            recognizer = self._recognizers.get(key)
            if recognizer is None:
                builder = factory or LocalBirdRecognizer
                recognizer = builder(
                    model_name=model_name,
                    device=device,
                    hf_mirror=hf_mirror,
                )
                if text_cache_dir:
                    recognizer.text_cache_dir = Path(text_cache_dir)
                self._recognizers[key] = recognizer
            return recognizer

    def clear(self) -> None:
        with self._lock:
            self._detectors.clear()
            self._recognizers.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "detectors": len(self._detectors),
                "recognizers": len(self._recognizers),
            }
