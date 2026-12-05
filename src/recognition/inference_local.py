import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
import torch
from pathlib import Path
from PIL import Image
from .bioclip_base import BirdRecognizer
from .model_registry import get_model_spec
from typing import List, Dict, Any

# Lazy import open_clip - will be imported after environment variables are set
_open_clip = None
MODEL_ROOT = Path(__file__).resolve().parents[2] / "data/models"
TEXT_PROMPT_TEMPLATE = "a photo of {label}, a type of bird."
TEXT_CACHE_VERSION = 1


class RecognitionCancelledError(Exception):
    """Raised when local recognition or label encoding is stopped cooperatively."""


def _get_process_rss_mb() -> float:
    try:
        import psutil

        return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    except Exception:
        pass

    try:
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        process = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.GetProcessMemoryInfo(
            process,
            ctypes.byref(counters),
            counters.cb,
        )
        return counters.WorkingSetSize / (1024 * 1024)
    except Exception:
        return -1.0

def _get_open_clip():
    """Lazy load open_clip to ensure HF mirror env vars are set first."""
    global _open_clip
    if _open_clip is None:
        import open_clip as _oc
        _open_clip = _oc
    return _open_clip

def _check_cuda_stable(max_retries: int = 3) -> bool:
    """
    Check if CUDA is actually stable and usable.
    Returns True if CUDA works, False otherwise.
    Uses retries to handle transient CUDA initialization issues.
    """
    if not torch.cuda.is_available():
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
        except Exception as exc:
            logging.warning(f"MPS stability check failed (attempt {attempt + 1}/{max_retries}): {exc}")
            time.sleep(0.05)

    return False


class LocalBirdRecognizer(BirdRecognizer):
    def __init__(
        self,
        model_name: str = "bioclip",
        device: str = None,
        hf_mirror: str = None,
        *,
        text_batch_size: int | None = None,
        image_batch_size: int | None = None,
        text_cache_dir: str | Path | None = None,
        stop_checker=None,
    ):
        self._memory_profile_enabled = os.getenv("WINGSCRIBE_PROFILE_MEMORY") == "1"
        self._text_features_lock = threading.Lock()
        self.text_batch_size = text_batch_size
        self.image_batch_size = image_batch_size
        self.text_cache_dir = Path(text_cache_dir) if text_cache_dir else (MODEL_ROOT / "text_cache")
        self.stop_checker = stop_checker
        # Set HuggingFace mirror if provided
        if hf_mirror:
            os.environ['HF_ENDPOINT'] = hf_mirror
            os.environ['HF_HUB_URL'] = hf_mirror
            # Use the current Xet transfer switch when supported by huggingface_hub.
            os.environ['HF_XET_HIGH_PERFORMANCE'] = '1'
            logging.info(f"Using HuggingFace mirror: {hf_mirror}")

        if device is None or device == "auto":
            # First check CUDA, then Apple Silicon MPS, then CPU.
            if torch.cuda.is_available():
                if _check_cuda_stable():
                    self.device = "cuda"
                elif _check_mps_stable():
                    logging.warning("CUDA available but not stable, falling back to MPS")
                    self.device = "mps"
                else:
                    logging.warning("CUDA available but not stable, falling back to CPU")
                    self.device = "cpu"
            elif _check_mps_stable():
                self.device = "mps"
            else:
                self.device = "cpu"
        else:
            self.device = device
            if self.device == "mps" and not (
                getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()
            ):
                logging.warning("MPS requested but unavailable, falling back to CPU")
                self.device = "cpu"

        self.model_spec = get_model_spec(model_name)
        self.model_id = self.model_spec.hub_model_id
        self.model_type_slug = self.model_spec.slug
        self.hf_mirror = hf_mirror  # Save for _load_model

        if self.model_spec.experimental:
            logging.warning(
                "%s is experimental and has substantially higher memory requirements; "
                "keep bioclip-2 as the production fallback",
                self.model_type_slug,
            )

        logging.info(f"Loading {model_name} ({self.model_id}) on {self.device}...")
        if self.device == "cpu":
            logging.info(
                "Local recognizer is running on CPU; first-time text encoding of full species "
                "labels may take several minutes and will be cached to disk for future runs."
            )

        self.cached_labels = None
        self.cached_text_features = None

        try:
            self._load_model()
        except RuntimeError as e:
            err = str(e)
            if ("CUDA" in err or "MPS" in err) and self.device != "cpu":
                logging.warning(f"{self.device.upper()} initialization failed: {e}. Falling back to CPU.")
                self.device = "cpu"
                self._load_model()
            else:
                raise e

    def _log_memory(self, stage: str):
        if not getattr(self, "_memory_profile_enabled", False):
            return

        rss_mb = _get_process_rss_mb()
        logging.info(
            "[MemoryProfile][LocalBirdRecognizer][%s][thread=%s] rss=%.1fMB device=%s",
            stage,
            threading.current_thread().name,
            rss_mb,
            self.device,
        )

    def _resolve_hf_checkpoint(self, local_dir: Path) -> Path | None:
        """Materialize a Hub checkpoint locally, avoiding Windows cache symlinks."""
        if not self.model_id.startswith("hf-hub:"):
            return None

        if self.model_id == 'hf-hub:imageomics/bioclip-2':
            from .model_download import download_bioclip2
            return download_bioclip2(local_dir, getattr(self, 'hf_mirror', None))

        from huggingface_hub import hf_hub_download

        repo_id = self.model_id[len("hf-hub:"):]
        errors = []
        for filename in ("open_clip_model.safetensors", "open_clip_pytorch_model.bin"):
            kwargs = {
                "repo_id": repo_id,
                "filename": filename,
                "local_dir": str(local_dir),
            }
            if getattr(self, "hf_mirror", None):
                kwargs["endpoint"] = self.hf_mirror

            try:
                checkpoint = Path(hf_hub_download(**kwargs))
                if not checkpoint.is_file() or checkpoint.stat().st_size <= 0:
                    raise OSError(f"Downloaded checkpoint is not a usable file: {checkpoint}")
                return checkpoint
            except Exception as exc:
                errors.append(f"{filename}: {exc}")

        raise OSError("; ".join(errors))

    def _load_model(self):
        import gc
        # Pre-emptive cleanup to avoid VRAM fragmentation causing spikes
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        # Suppress verbose logging during model download
        import logging
        _verbose_loggers = []

        # Store and suppress root logger level
        root_logger = logging.getLogger()
        _verbose_loggers.append((None, root_logger.level))  # None marks root logger
        root_logger.setLevel(logging.WARNING)

        # Suppress open_clip factory logger
        logger = logging.getLogger('open_clip.factory')
        _verbose_loggers.append((logger, logger.level))
        logger.setLevel(logging.WARNING)

        # Also suppress httpx
        logger = logging.getLogger('httpx')
        _verbose_loggers.append((logger, logger.level))
        logger.setLevel(logging.WARNING)

        # Check for local model in specific subfolder
        local_model_root = MODEL_ROOT
        local_model_path = local_model_root / self.model_type_slug
        model_spec = getattr(self, "model_spec", None) or get_model_spec(self.model_type_slug)

        # RTX 4060/Laptop Fix: Use fp16 for CUDA to reduce bandwidth spike/power surge
        precision = 'fp16' if self.device == 'cuda' else 'fp32'

        # Try multiple parameter combinations for open_clip compatibility
        oc = _get_open_clip()

        # Strategy 1: Full parameters (newer open_clip versions)
        model_kwargs = {
            "precision": precision,
            "device": self.device
        }

        # Try local path first
        local_checkpoints = (
            local_model_path / "open_clip_model.safetensors",
            local_model_path / "open_clip_pytorch_model.bin",
        )
        ckpt_path = next((path for path in local_checkpoints if path.exists()), local_checkpoints[-1])
        use_local = ckpt_path.exists()

        if not use_local:
            try:
                cached_checkpoint = self._resolve_hf_checkpoint(local_model_path)
                if cached_checkpoint is not None:
                    ckpt_path = cached_checkpoint
                    use_local = True
                    logging.info(
                        f"Loading cached Hub checkpoint locally: {ckpt_path} "
                        f"(Precision: {precision})"
                    )
            except Exception as e:
                if self.model_id == 'hf-hub:imageomics/bioclip-2':
                    for logger, level in _verbose_loggers:
                        (logging.getLogger() if logger is None else logger).setLevel(level)
                    raise OSError('Unable to prepare pinned BioCLIP2 weights. Check the mirror connection and model directory.') from e
                logging.warning(
                    "Could not resolve a local Hub checkpoint; falling back to open_clip HF loading: %s",
                    e,
                )

        try:
            try:
                if use_local:
                    logging.info(f"Loading from local checkpoint: {ckpt_path} (Precision: {precision})")
                    self.model, _, self.preprocess = oc.create_model_and_transforms(
                        model_spec.architecture,
                        pretrained=str(ckpt_path),
                        **model_kwargs
                    )
                else:
                    logging.info(f"Local checkpoint not found at {ckpt_path}, loading from Hub: {self.model_id}")
                    self.model, _, self.preprocess = oc.create_model_and_transforms(
                        self.model_id,
                        **model_kwargs
                    )
            except TypeError as e:
                error_msg = str(e)
                # Strategy 2: Remove device parameter (older versions)
                if 'device' in error_msg or 'unexpected keyword argument' in error_msg:
                    logging.warning(f"open_clip doesn't support 'device' param: {e}. Trying without device...")
                    model_kwargs.pop("device", None)
                    try:
                        if use_local:
                            self.model, _, self.preprocess = oc.create_model_and_transforms(
                                model_spec.architecture,
                                pretrained=str(ckpt_path),
                                **model_kwargs
                            )
                        else:
                            self.model, _, self.preprocess = oc.create_model_and_transforms(
                                self.model_id,
                                **model_kwargs
                            )
                        self.model.to(self.device)
                    except TypeError as e2:
                        # Strategy 3: Remove precision parameter as well
                        logging.warning(f"open_clip doesn't support 'precision' param: {e2}. Using fp32 default...")
                        model_kwargs.pop("precision", None)
                        self.model, _, self.preprocess = oc.create_model_and_transforms(
                            self.model_id if not use_local else model_spec.architecture,
                            pretrained=str(ckpt_path) if use_local else self.model_id
                        )
                        self.model.to(self.device)
                else:
                    raise e

            # Ensure tokenizer is ready
            tokenizer_id = model_spec.architecture if use_local else self.model_id
            self.tokenizer = _get_open_clip().get_tokenizer(tokenizer_id)
        finally:
            # Restore logging levels even if model loading fails midway
            for logger, level in _verbose_loggers:
                if logger is None:
                    # Restore root logger level
                    logging.getLogger().setLevel(level)
                else:
                    logger.setLevel(level)

        # Verify model device
        try:
            param_device = next(self.model.parameters()).device
            logging.info(f"Model loaded successfully. Model parameters are on: {param_device}")
            if self.device == 'cuda' and param_device.type == 'cpu':
                logging.warning("CRITICAL: Model requested on CUDA but parameters are on CPU!")
        except Exception as e:
            logging.warning(f"Could not verify model device: {e}")

        logging.info("Model loaded successfully.")
        self._log_memory("after_model_load")

    def _text_cache_path(self, candidate_labels: List[str]) -> Path | None:
        cache_dir = getattr(self, "text_cache_dir", None)
        model_id = getattr(self, "model_id", None)
        if not cache_dir or not model_id:
            return None
        spec = getattr(self, "model_spec", None)
        arch = spec.architecture if spec is not None else ""
        slug_raw = getattr(self, "model_type_slug", None) or "bioclip"
        slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(slug_raw))
        payload = json.dumps(
            [TEXT_CACHE_VERSION, model_id, arch, TEXT_PROMPT_TEMPLATE, list(candidate_labels)],
            ensure_ascii=False,
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
        return Path(cache_dir) / f"{slug}_{digest}.pt"

    def _load_text_features_from_disk(self, candidate_labels: List[str]) -> torch.Tensor | None:
        cache_path = self._text_cache_path(candidate_labels)
        if cache_path is None or not cache_path.is_file():
            return None
        try:
            try:
                tensor = torch.load(cache_path, map_location="cpu", weights_only=True)
            except TypeError:
                tensor = torch.load(cache_path, map_location="cpu")
            if not isinstance(tensor, torch.Tensor) or tensor.ndim != 2 or tensor.shape[0] != len(candidate_labels):
                raise ValueError("Invalid cached text feature tensor shape")
            target_dtype = torch.float16 if "cuda" in str(self.device) else torch.float32
            return tensor.to(device=self.device, dtype=target_dtype)
        except Exception as exc:
            logging.warning(f"Ignoring unusable text feature cache {cache_path.name}: {exc}")
            return None

    def _save_text_features_to_disk(self, candidate_labels: List[str], features: torch.Tensor) -> None:
        cache_path = self._text_cache_path(candidate_labels)
        if cache_path is None:
            return
        temp_path = None
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cpu_half = features.detach().to(device="cpu", dtype=torch.float16)
            fd, temp_name = tempfile.mkstemp(prefix=f"{cache_path.stem}_", suffix=".tmp", dir=str(cache_path.parent))
            os.close(fd)
            temp_path = Path(temp_name)
            torch.save(cpu_half, temp_path)
            os.replace(temp_path, cache_path)
            temp_path = None
            logging.info(f"Saved text features disk cache: {cache_path}")
        except Exception as exc:
            logging.warning(f"Failed to persist text features cache {cache_path}: {exc}")
            if temp_path is not None and temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    def _get_text_features(self, candidate_labels):
        # Check if cache is valid
        if self.cached_labels == candidate_labels and self.cached_text_features is not None:
            logging.debug("Text features cache hit.")
            return self.cached_text_features

        if not hasattr(self, "_text_features_lock"):
            self._text_features_lock = threading.Lock()

        with self._text_features_lock:
            if self.cached_labels == candidate_labels and self.cached_text_features is not None:
                logging.debug("Text features cache hit after lock acquisition.")
                return self.cached_text_features

            disk_t0 = time.monotonic()
            disk_features = self._load_text_features_from_disk(candidate_labels)
            if disk_features is not None:
                self.cached_labels = list(candidate_labels)
                self.cached_text_features = disk_features
                logging.info(
                    f"Loaded {len(candidate_labels)} cached text labels from disk "
                    f"in {time.monotonic() - disk_t0:.2f}s."
                )
                return disk_features

            logging.info(f"Cache miss. Encoding {len(candidate_labels)} text labels (this may take a moment)...")
            self._log_memory(f"before_text_encode labels={len(candidate_labels)}")

            prompted_labels = [TEXT_PROMPT_TEMPLATE.format(label=label) for label in candidate_labels]
            tokens = self.tokenizer(prompted_labels)  # CPU tensor first

            configured_batch = getattr(self, "text_batch_size", None)
            if "cuda" in str(self.device):
                batch_size = max(1, int(configured_batch or 512))
            elif "mps" in str(self.device):
                batch_size = max(1, int(configured_batch or 256))
            else:
                batch_size = max(1, min(int(configured_batch or 64), 64))

            text_features_list = []
            device_type = "cuda" if "cuda" in str(self.device) else "cpu"
            total_labels = len(tokens)
            total_batches = max(1, (total_labels + batch_size - 1) // batch_size)
            log_every_batches = 1 if total_batches <= 10 else max(1, total_batches // 20)
            stop_checker = getattr(self, "stop_checker", None)
            encode_t0 = time.monotonic()
            last_log_t = encode_t0

            with torch.no_grad(), torch.amp.autocast(device_type=device_type, enabled=(device_type == "cuda")):
                for batch_idx, i in enumerate(range(0, total_labels, batch_size), start=1):
                    if callable(stop_checker) and stop_checker():
                        logging.info("Text label encoding stopped by user request.")
                        raise RecognitionCancelledError("Text label encoding cancelled by stop request")

                    batch_tokens = tokens[i : i + batch_size].to(self.device)
                    batch_features = self.model.encode_text(batch_tokens)
                    # Normalize immediately to save memory and prep for cosine sim
                    batch_features = batch_features / batch_features.norm(dim=-1, keepdim=True)
                    text_features_list.append(batch_features)

                    now = time.monotonic()
                    done = min(i + len(batch_tokens), total_labels)
                    if (
                        batch_idx == 1
                        or batch_idx == total_batches
                        or batch_idx % log_every_batches == 0
                        or (now - last_log_t) >= 5.0
                    ):
                        elapsed = now - encode_t0
                        rate = done / elapsed if elapsed > 0 else 0.0
                        eta = ((total_labels - done) / rate) if rate > 0 else 0.0
                        pct = (done / total_labels * 100.0) if total_labels > 0 else 100.0
                        logging.info(
                            f"Encoding text labels: {done}/{total_labels} "
                            f"({pct:.1f}%, {elapsed:.1f}s elapsed, ~{eta:.0f}s remaining)"
                        )
                        last_log_t = now

            # Concatenate all features
            all_text_features = torch.cat(text_features_list, dim=0)

            # Update disk + memory cache
            self._save_text_features_to_disk(candidate_labels, all_text_features)
            self.cached_labels = list(candidate_labels)
            self.cached_text_features = all_text_features
            logging.info(f"Text features encoded and cached ({time.monotonic() - encode_t0:.1f}s).")
            self._log_memory(f"after_text_encode labels={len(candidate_labels)}")

            return all_text_features

    def predict_batch(
        self,
        image_paths: List[str],
        candidate_labels: List[str],
        top_k: int = 5,
        batch_size: int | None = None,
    ) -> List[List[Dict[str, Any]]]:
        """
        Predict a batch of images.
        Returns a list of result lists (one result list per image).
        """
        if not candidate_labels:
            return [[] for _ in image_paths]

        def _invoke():
            if batch_size is None:
                return self._do_predict_batch(image_paths, candidate_labels, top_k)
            return self._do_predict_batch(image_paths, candidate_labels, top_k, batch_size=batch_size)

        try:
            return _invoke()
        except RecognitionCancelledError:
            raise
        except RuntimeError as e:
            err = str(e)
            if ("CUDA" in err or "MPS" in err) and self.device != "cpu":
                logging.warning(f"{self.device.upper()} batch prediction failed: {e}. Falling back to CPU.")
                self._move_to_cpu()
                res = _invoke()
                return res
            else:
                logging.error(f"Batch recognition error: {e}")
                return [[] for _ in image_paths]

    def _move_to_cpu(self):
        self.device = "cpu"
        self.model.to("cpu")
        self.cached_text_features = None

    def _resolve_image_batch_size(self, batch_size: int | None = None) -> int:
        raw = batch_size if batch_size is not None else getattr(self, "image_batch_size", None)
        return max(1, int(raw or 16))

    def encode_images(self, image_paths: List[str], batch_size: int | None = None) -> torch.Tensor:
        """Encode a complete image batch into normalized embeddings."""
        def _invoke():
            if batch_size is None:
                return self._encode_image_paths(image_paths, skip_invalid=False)
            return self._encode_image_paths(image_paths, skip_invalid=False, batch_size=batch_size)

        try:
            features, _ = _invoke()
            return features
        except RecognitionCancelledError:
            raise
        except RuntimeError as e:
            err = str(e)
            if ("CUDA" in err or "MPS" in err) and self.device != "cpu":
                logging.warning(f"{self.device.upper()} image encoding failed: {e}. Falling back to CPU.")
                self._move_to_cpu()
                features, _ = _invoke()
                return features
            raise

    def _encode_image_paths(self, image_paths, *, skip_invalid, batch_size: int | None = None):
        if not image_paths:
            return torch.empty((0, 0), device=self.device), []

        chunk_size = self._resolve_image_batch_size(batch_size)
        valid_indices = []
        feature_chunks = []
        device_type = 'cuda' if 'cuda' in str(self.device) else 'cpu'
        stop_checker = getattr(self, "stop_checker", None)

        for start in range(0, len(image_paths), chunk_size):
            if callable(stop_checker) and stop_checker():
                logging.info("Image encoding stopped by user request.")
                raise RecognitionCancelledError("Image encoding cancelled by stop request")

            chunk_tensors = []
            for idx in range(start, min(start + chunk_size, len(image_paths))):
                path = image_paths[idx]
                try:
                    with Image.open(path) as img:
                        tensor = self.preprocess(img)
                    chunk_tensors.append(tensor)
                    valid_indices.append(idx)
                except Exception as e:
                    if not skip_invalid:
                        raise ValueError(f"Failed to load image {path}: {e}") from e
                    logging.error(f"Failed to load image for batch {path}: {e}")

            if not chunk_tensors:
                continue

            self._log_memory(f"before_image_stack batch={len(chunk_tensors)}")
            image_input = torch.stack(chunk_tensors).to(self.device)
            self._log_memory(f"after_image_stack batch={len(chunk_tensors)}")

            with torch.no_grad(), torch.amp.autocast(device_type=device_type, enabled=(device_type == 'cuda')):
                chunk_features = self.model.encode_image(image_input)
                chunk_features = chunk_features / chunk_features.norm(dim=-1, keepdim=True)
            self._log_memory(f"after_batch_inference batch={len(chunk_tensors)}")
            feature_chunks.append(chunk_features)

        if not feature_chunks:
            return torch.empty((0, 0), device=self.device), []

        return torch.cat(feature_chunks, dim=0), valid_indices

    def classify_embeddings(
        self,
        image_features: torch.Tensor,
        candidate_labels: List[str],
        top_k: int = 5,
    ) -> List[List[Dict[str, Any]]]:
        """Classify embeddings while preserving the existing softmax result format."""
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        logits = self.score_embeddings(image_features, candidate_labels)
        if logits.shape[1] == 0:
            return [[] for _ in range(logits.shape[0])]

        text_probs = logits.softmax(dim=-1)
        top_probs, top_indices = text_probs.topk(min(top_k, len(candidate_labels)), dim=1)
        batch_results = []
        for row_probs, row_indices in zip(top_probs, top_indices):
            batch_results.append([
                {
                    "scientific_name": candidate_labels[index.item()],
                    "confidence": probability.item(),
                }
                for probability, index in zip(row_probs, row_indices)
            ])
        return batch_results

    def score_embeddings(
        self,
        image_features: torch.Tensor,
        candidate_labels: List[str],
    ) -> torch.Tensor:
        """Return pre-softmax visual logits for every image and candidate label."""
        if image_features.ndim == 1:
            image_features = image_features.unsqueeze(0)
        if image_features.ndim != 2:
            raise ValueError("image_features must be a 1D or 2D tensor")
        if not candidate_labels:
            return torch.empty(
                (image_features.shape[0], 0),
                device=self.device,
                dtype=image_features.dtype,
            )
        if image_features.shape[0] == 0:
            return torch.empty(
                (0, len(candidate_labels)),
                device=self.device,
                dtype=image_features.dtype,
            )

        image_features = image_features.to(self.device)
        image_features = image_features / image_features.norm(dim=-1, keepdim=True)
        text_features = self._get_text_features(candidate_labels)

        device_type = 'cuda' if 'cuda' in self.device else 'cpu'
        with torch.no_grad(), torch.amp.autocast(device_type=device_type, enabled=(device_type == 'cuda')):
            return 100.0 * image_features @ text_features.T

    def _do_predict_batch(self, image_paths, candidate_labels, top_k, batch_size: int | None = None):
        if batch_size is None:
            image_features, valid_indices = self._encode_image_paths(image_paths, skip_invalid=True)
        else:
            image_features, valid_indices = self._encode_image_paths(
                image_paths, skip_invalid=True, batch_size=batch_size
            )
        if not valid_indices:
            return [[] for _ in image_paths]

        valid_results = self.classify_embeddings(image_features, candidate_labels, top_k)
        batch_results = [[] for _ in image_paths]
        for original_idx, result in zip(valid_indices, valid_results):
            batch_results[original_idx] = result
        return batch_results

    def predict(self, image_path: str, candidate_labels: List[str], top_k: int = 5) -> List[Dict[str, Any]]:
        """
        Predict using zero-shot classification via OpenCLIP.
        """
        if not candidate_labels:
            logging.warning("No candidate labels provided.")
            return []

        try:
            return self._do_predict(image_path, candidate_labels, top_k)
        except RuntimeError as e:
            err = str(e)
            if ("CUDA" in err or "MPS" in err) and self.device != "cpu":
                logging.warning(f"{self.device.upper()} prediction failed: {e}. Falling back to CPU for this request.")
                self._move_to_cpu()
                res = self._do_predict(image_path, candidate_labels, top_k)
                return res
            else:
                logging.error(f"Recognition error: {e}")
                return []

    def _do_predict(self, image_path, candidate_labels, top_k):
        return self._do_predict_batch([image_path], candidate_labels, top_k)[0]

