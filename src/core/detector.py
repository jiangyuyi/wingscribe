import yaml
from ultralytics import YOLO
import logging
import torch
import os
import threading

def _check_cuda_stable(max_retries: int = 3) -> bool:
    """
    Check if CUDA is actually stable and usable.
    Returns True if CUDA works, False otherwise.
    Uses retries to handle transient CUDA initialization issues.
    """
    if not torch.cuda.is_available():
        logging.info("torch.cuda.is_available() returned False")
        return False

    for attempt in range(max_retries):
        try:
            # Try a simple CUDA operation to verify it works
            test_tensor = torch.zeros(1, device='cuda')
            _ = test_tensor + 1
            # Also try a synchronization to ensure CUDA is fully initialized
            torch.cuda.synchronize()
            del test_tensor
            torch.cuda.empty_cache()
            logging.info(f"CUDA stability check passed (attempt {attempt + 1})")
            return True
        except Exception as e:
            logging.warning(f"CUDA stability check failed (attempt {attempt + 1}/{max_retries}): {e}")
            # Small delay before retry
            import time
            time.sleep(0.1)

    return False


def _check_mps_stable(max_retries: int = 2) -> bool:
    """Check if Apple Silicon MPS backend is actually usable."""
    mps_backend = getattr(torch.backends, "mps", None)
    if not (mps_backend and mps_backend.is_available()):
        return False

    for attempt in range(max_retries):
        try:
            test_tensor = torch.zeros(1, device="mps")
            _ = test_tensor + 1
            if hasattr(torch, "mps") and hasattr(torch.mps, "synchronize"):
                torch.mps.synchronize()
            del test_tensor
            return True
        except Exception as e:
            logging.warning(f"MPS stability check failed (attempt {attempt + 1}/{max_retries}): {e}")
            import time
            time.sleep(0.05)

    return False


class BirdDetector:
    def __init__(self, model_path: str, confidence: float = 0.5, device: str = "auto"):
        """
        Initialize the YOLO26 bird detector.
        Supports YOLOv8, YOLOv11, YOLO26 models via Ultralytics API.
        """
        self.confidence = confidence
        self.bird_class_id = 14  # COCO class for 'bird'
        self.model_path = model_path  # Store for reloading
        self.reload_count = 0  # Track reloads to avoid infinite loop
        self._model = None  # Lazy load
        # Ultralytics initializes and mutates its predictor during inference.
        self._inference_lock = threading.RLock()

        # Determine device with careful checking
        if device == "auto":
            if torch.cuda.is_available():
                logging.info("CUDA available, performing stability check...")
                if _check_cuda_stable():
                    self.device = "cuda"
                    logging.info("CUDA confirmed stable, using CUDA")
                elif _check_mps_stable():
                    logging.warning("CUDA stability check failed after retries, using MPS")
                    self.device = "mps"
                else:
                    logging.warning("CUDA stability check failed after retries, using CPU")
                    self.device = "cpu"
            elif _check_mps_stable():
                self.device = "mps"
                logging.info("MPS confirmed stable, using MPS")
            else:
                logging.info("CUDA/MPS not available, using CPU")
                self.device = "cpu"
        else:
            self.device = device

        # Final verification before loading model
        if self.device == "cuda" and not torch.cuda.is_available():
            logging.warning("CUDA became unavailable between check and model load, falling back to CPU")
            self.device = "cpu"
        elif self.device == "mps" and not (
            getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()
        ):
            logging.warning("MPS became unavailable between check and model load, falling back to CPU")
            self.device = "cpu"

        logging.info(f"Device selected: {self.device}")
        # Model will be loaded lazily when first used

    @property
    def model(self):
        """Lazy load the model on first access."""
        with self._inference_lock:
            if self._model is None:
                self._load_model()
            return self._model

    def _load_model(self):
        """Load or reload the YOLO model."""
        if not os.path.exists(self.model_path):
            logging.warning(f"YOLO model not found at {self.model_path}, downloading yolo26n.pt...")
            self._model = YOLO("yolo26n.pt")
        else:
            self._model = YOLO(self.model_path)
        logging.info(f"YOLO detector initialized on {self.device}")

    def detect(
        self,
        image_path: str,
        confidence: float | None = None,
        imgsz: int | None = None,
    ):
        """
        Detect birds in the image.
        """
        with self._inference_lock:
            return self._detect_locked(image_path, confidence=confidence, imgsz=imgsz)

    def detect_with_fallback(
        self,
        image_path: str,
        confidence: float | None = None,
        fallback_imgsz: int | None = 1280,
    ):
        """Detect birds at default size first, retrying at `fallback_imgsz` only on miss."""
        boxes = self.detect(image_path, confidence=confidence)
        if not boxes and fallback_imgsz and int(fallback_imgsz) > 0:
            boxes = self.detect(image_path, confidence=confidence, imgsz=int(fallback_imgsz))
            if boxes:
                logging.info(
                    "Fallback YOLO imgsz=%s recovered %d bird(s) in %s",
                    int(fallback_imgsz),
                    len(boxes),
                    os.path.basename(str(image_path)),
                )
        return boxes

    def detect_boxes(
        self,
        source,
        *,
        confidence: float | None = None,
        imgsz: int | None = None,
    ) -> list[list[float]]:
        """Detect bird bounding boxes [x1, y1, x2, y2] for a path or ndarray."""
        with self._inference_lock:
            boxes = self._detect_locked(
                source,
                confidence=confidence,
                imgsz=imgsz,
                classes=[self.bird_class_id],
            )
            return [coords for coords, _ in boxes]

    def _detect_locked(
        self,
        source,
        *,
        confidence: float | None = None,
        imgsz: int | None = None,
        classes: list[int] | None = None,
    ):
        # Ensure model is loaded before detection
        _ = self.model

        predict_kwargs = {
            "source": source,
            "conf": self.confidence if confidence is None else confidence,
            "verbose": False,
            "device": self.device,
        }
        if imgsz is not None:
            predict_kwargs["imgsz"] = imgsz
        if classes is not None:
            predict_kwargs["classes"] = classes

        try:
            results = self.model.predict(**predict_kwargs)
        except Exception as e:
            error_str = str(e)
            # Handle model compatibility errors - reload model once
            if "Conv" in error_str and "bn" in error_str:
                if self.reload_count < 2:  # Limit reload attempts
                    self.reload_count += 1
                    self._load_model()
                    results = self.model.predict(**predict_kwargs)
                else:
                    raise
            elif ("CUDA" in error_str or "MPS" in error_str) and self.device != "cpu":
                logging.warning(f"{self.device.upper()} detection failed: {e}. Falling back to CPU.")
                self.device = "cpu"
                predict_kwargs["device"] = "cpu"
                results = self.model.predict(**predict_kwargs)
            else:
                raise

        target_classes = set(classes) if classes is not None else {self.bird_class_id}
        bird_boxes = []
        for result in results:
            for box in result.boxes:
                if int(box.cls) in target_classes:
                    # Convert to list of floats [x1, y1, x2, y2]
                    coords = box.xyxy[0].tolist()
                    score = float(box.conf[0])
                    bird_boxes.append((coords, score))

        return bird_boxes

if __name__ == "__main__":
    # Quick test if run directly
    detector = BirdDetector("yolo26n.pt")
    print("Detector initialized.")
