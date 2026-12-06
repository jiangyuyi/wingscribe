import os
import sys
import argparse
import yaml
import logging
import hashlib
import time
import json
import threading
import tempfile
from copy import deepcopy
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
from datetime import datetime

# Add project root to sys.path to allow running as script
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.append(PROJECT_ROOT)

from src.metadata.ioc_manager import IOCManager
from src.storage.catalogue import AssetCatalogue
from src.storage.scan_observer import observe_image
from src.storage.pipeline_jobs import pipeline_job
from src.storage.archive_publication import ArchivePublisher
from src.metadata.taxonomy_catalogue import ensure_taxonomy, current_release
from src.metadata.avilist import DEFAULT_CATALOGUE, VERSION, load_catalogue
from src.core.detector import BirdDetector
from src.core.quality import QualityEvaluator, QualityResult
from src.core.processor import ImageProcessor
from src.recognition.inference_local import LocalBirdRecognizer, RecognitionCancelledError
from src.recognition.inference_dongniao import DongniaoRecognizer
from src.recognition.region_filter import selector_from_config, RegionFilterError
from src.metadata.exif_writer import ExifWriter
from src.utils.config_loader import load_config, validate_paths_config
from src.utils.env_check import check_system_dependencies

from src.core.io.local import LocalProvider, SecurityViolationError
from src.core.io.path_generator import PathGenerator
from src.core.io.path_parser import PathParser
from src.core.io.path_utils import is_within_directory
from src.core.io.folder_selection import FolderSelection

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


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

class SmartScanner:
    def __init__(self, root_path: Path, start_date: str = None, end_date: str = None, exclude_dirs: list = None):
        self.root_path = root_path
        self.start_date = int(start_date) if start_date else 0
        self.end_date = int(end_date) if end_date else 99999999
        # Normalize exclude dirs to absolute paths
        self.exclude_dirs = []
        if exclude_dirs:
            for d in exclude_dirs:
                try:
                    self.exclude_dirs.append(Path(d).resolve())
                except:
                    pass

    def _is_in_range(self, d_start, d_end):
        if not d_start: return True # No date info, assume safe to explore
        
        # d_start is always present if d_end is present
        start_int = int(d_start)
        end_int = int(d_end) if d_end else start_int
        
        # Check intersection
        # Folder range: [start_int, end_int]
        # Query range: [self.start_date, self.end_date]
        return not (end_int < self.start_date or start_int > self.end_date)

    def scan(self, current_path: Path):
        provider = LocalProvider(str(self.root_path))
        provider.strict = True
        for entry in provider.list_dir(str(current_path), recursive=False):
            if getattr(self, 'stop_checker', lambda: False)():
                return
            if not entry.is_dir:
                yield entry
                continue
            entry_path = Path(entry.path)
            if any(is_within_directory(entry_path, ex) for ex in self.exclude_dirs):
                continue
            d_start, d_end, _ = PathParser.parse_folder_name(entry.name)
            if self._is_in_range(d_start, d_end):
                yield from self.scan(entry_path)


class WingScribePipeline:
    def __init__(self, config_path: str = "config/settings.yaml", init_timeout: int = 120, config_override: dict = None, model_pool=None):
        """
        Initialize the pipeline.

        Args:
            config_path: Path to config file
            init_timeout: Maximum seconds to wait for model loading (default 120s)
        """
        # Use centralized config loader
        config_file = Path(config_path)
        if not config_file.is_absolute():
            config_file = Path(PROJECT_ROOT) / config_file
        self.config = (load_config(str(config_file), str(config_file.parent / "secrets.yaml"))
                       if config_override is None else deepcopy(config_override))
        paths = self.config.get("paths", {})
        for key in ("db_path", "foreign_list", "china_list", "china_catalogue_path", "taxonomy_catalogue_path"):
            if paths.get(key) and not Path(paths[key]).is_absolute():
                paths[key] = str(Path(PROJECT_ROOT) / paths[key])
        processing = self.config.get("processing", {})
        if processing.get("yolo_model") and not Path(processing["yolo_model"]).is_absolute():
            processing["yolo_model"] = str(Path(PROJECT_ROOT) / processing["yolo_model"])

        # Validate paths configuration
        is_valid, errors = validate_paths_config(self.config)
        if not is_valid:
            logging.error(f"Configuration validation failed: {errors}")
            for err in errors:
                logging.error(f"  - {err}")
            raise ValueError(f"Invalid paths configuration: {errors}")

        # Get source directory (photo base directory)
        sources = self.config.get('paths', {}).get('sources', [])
        source_dir = ''
        if sources and len(sources) > 0:
            source_dir = sources[0].get('path', '')

        # Resolve database paths against the project root
        db_path_config = self.config['paths'].get('db_path')
        if db_path_config is None:
            # Default: project-local database
            db_path = Path(PROJECT_ROOT) / 'data/db/wingscribe.db'
        elif Path(db_path_config).is_absolute():
            db_path = Path(db_path_config)
        else:
            db_path = Path(db_path_config)

        # Path Generator - output.root_dir is now always absolute (required)
        paths_conf = self.config['paths']
        out_conf = paths_conf.get('output', {})
        output_root = out_conf.get('root_dir', '')
        if not output_root:
            raise ValueError("output.root_dir is required (must be absolute path)")

        self.db = IOCManager(
            str(db_path),
            source_base_dir=source_dir,
            processed_base_dir=output_root
        )
        try:
            self.catalogue = AssetCatalogue(db_path)
            self.catalogue.initialize(backup_dir=db_path.parent / 'backups')
            self.archive_publisher = ArchivePublisher(self.catalogue, self.db, output_root)
            self.device = self.config['processing'].get('device', 'cpu')

            # 日志等级配置
            self.log_level = self.config.get('web', {}).get('log_level', 'info').lower()
            self.memory_profile_enabled = os.getenv("WINGSCRIBE_PROFILE_MEMORY") == "1"
            # 进度跟踪
            self.total_files = 0
            self.processed_count = 0
            self._progress_callback = None
            self._summary_callback = None
            self._stop_checker = None
            self._summary_lock = threading.Lock()
            self.run_summary = self._empty_run_summary()

            # Lazy load detector with timeout protection
            self.model_pool = model_pool
            self._detector = None
            self._detector_loaded = False
            self._detector_lock = threading.Lock()
            self._init_timeout = init_timeout

            self.recognizer = None # Lazy load later
            self.exif_writer = ExifWriter()

            self.path_generator = PathGenerator(
                template=out_conf.get('structure_template', "{year}/{location}/{species_cn}/{filename}"),
                output_root=output_root
            )
            self.write_back_raw = out_conf.get('write_back_to_source', False)

            # Store source_dir and output_root for relative path conversion and exclusion
            self.source_dir = source_dir
            self.output_root = output_root  # Absolute path for exclusion
        
            # Recognizer init lock
            self.batch_lock = threading.Lock()
            self._recognizer_inference_lock = threading.Lock()
            self._recognizer_init_error = None
            self.inference_batch_size = self.config.get('recognition', {}).get('local', {}).get('inference_batch_size', 16)

            # Existing hashes for fast deduplication (loaded on demand)
            self.existing_hashes = None

            self.all_labels = self._get_taxonomy_labels()
            self._region_selector = selector_from_config(
                self.all_labels,
                getattr(self, 'taxonomy_version', ''),
                self.config,
            )
            self._logged_regions = set()
            if self.config.get('recognition', {}).get('region_filter') in ('china', 'auto'):
                # Validate required regional resources before scheduling photos.
                self._region_selector.select(self.config['recognition']['region_filter'], '')
        except Exception:
            self.db.close()
            raise

    def set_progress_callback(self, callback):
        """设置进度回调函数"""
        self._progress_callback = callback

    @staticmethod
    def _empty_run_summary() -> dict[str, int]:
        return {
            'succeeded': 0,
            'no_detection': 0,
            'quality_filtered': 0,
            'skipped': 0,
            'failed': 0,
        }

    def _reset_run_summary(self) -> None:
        lock = getattr(self, '_summary_lock', None)
        if lock is None:
            lock = self._summary_lock = threading.Lock()
        with lock:
            self.run_summary = self._empty_run_summary()
        cb = getattr(self, '_summary_callback', None)
        if cb is not None:
            cb(dict(self.run_summary))

    def record_run_outcome(self, outcome: str) -> None:
        lock = getattr(self, '_summary_lock', None)
        if lock is None:
            lock = self._summary_lock = threading.Lock()
        with lock:
            summary = getattr(self, 'run_summary', None)
            if not isinstance(summary, dict):
                summary = self._empty_run_summary()
                self.run_summary = summary
            key = outcome if outcome in summary else 'failed'
            summary[key] += 1
            snapshot = dict(summary)
        cb = getattr(self, '_summary_callback', None)
        if cb is not None:
            cb(snapshot)

    def _format_summary_line(self, label: str, processed_count: int, duration: float) -> str:
        summary = getattr(self, 'run_summary', None) or self._empty_run_summary()
        total = max(processed_count, sum(summary.values()))
        if sum(summary.values()) == 0:
            return f"{label}: processed={processed_count}, duration={duration:.2f}s"
        return (
            f"{label}: 共 {total} 张｜检出归档 {summary.get('succeeded', 0)}"
            f"｜未检出 {summary.get('no_detection', 0)}"
            f"｜模糊跳过 {summary.get('quality_filtered', 0)}"
            f"｜跳过重复/拒绝 {summary.get('skipped', 0)}"
            f"｜失败 {summary.get('failed', 0)}（耗时 {duration:.2f}s）"
        )

    def _log_memory(self, stage: str):
        if not getattr(self, "memory_profile_enabled", False):
            return

        logging.info(
            "[MemoryProfile][Pipeline][%s][thread=%s] rss=%.1fMB recognizer=%s detector_loaded=%s",
            stage,
            threading.current_thread().name,
            _get_process_rss_mb(),
            type(self.recognizer).__name__ if self.recognizer is not None else "None",
            self._detector_loaded,
        )

    def set_stop_checker(self, callback):
        """Register a cooperative stop checker."""
        self._stop_checker = callback

    def _should_stop(self) -> bool:
        stop_checker = getattr(self, "_stop_checker", None)
        if stop_checker is None:
            return False

        try:
            return bool(stop_checker())
        except Exception as exc:
            logging.warning(f"Stop checker failed, ignoring stop signal: {exc}")
            return False

    def _emit_progress(self):
        """发送进度更新"""
        if self._progress_callback and self.total_files > 0:
            self._progress_callback(self.processed_count, self.total_files)

    @property
    def detector(self):
        """Lazy load detector with thread-safe initialization."""
        # Double-check locking pattern for thread safety
        if self._detector is None:
            with self._detector_lock:
                if self._detector is None and not self._detector_loaded:
                    import signal
                    import functools

                    class TimeoutError(Exception):
                        pass

                    def timeout_handler(signum, frame):
                        raise TimeoutError("Model loading timed out")

                    # Set alarm for timeout (only works on Unix-like systems and main thread)
                    # On Windows or non-main threads, we'll skip the timeout protection
                    use_signal = hasattr(signal, 'SIGALRM') and threading.current_thread() == threading.main_thread()

                    if use_signal:
                        old_handler = signal.signal(signal.SIGALRM, timeout_handler)
                        signal.alarm(self._init_timeout)

                    try:
                        model_path = self.config['processing']['yolo_model']
                        conf = self.config['processing']['confidence_threshold']
                        logging.info(f"Loading YOLO model: {model_path}")
                        pool = getattr(self, 'model_pool', None)
                        if pool is not None:
                            self._detector = pool.get_detector(
                                model_path,
                                confidence=conf,
                                device=self.device,
                                factory=BirdDetector,
                            )
                        else:
                            self._detector = BirdDetector(
                                model_path,
                                conf,
                                device=self.device
                            )
                        self._detector_loaded = True
                        logging.info("YOLO model loaded successfully")
                    except TimeoutError:
                        logging.error(f"Detector loading timed out after {self._init_timeout} seconds")
                        self._detector_loaded = True
                        raise
                    except Exception as e:
                        logging.error(f"Failed to load detector: {e}")
                        raise
                    finally:
                        if use_signal:
                            signal.alarm(0)
                            signal.signal(signal.SIGALRM, old_handler)

        return self._detector

    def _load_list(self, path_str):
        path = Path(path_str)
        if not path.is_absolute():
            path = Path(PROJECT_ROOT) / path
        if path.exists():
            with open(path, 'r', encoding='utf-8') as f:
                return set(line.strip() for line in f if line.strip())
        return set()

    def _calculate_file_hash(self, provider, file_path: str, size: int) -> str:
        """
        Calculate partial SHA256 hash for fast deduplication.
        """
        sha256 = hashlib.sha256()
        
        data = provider.read_bytes(file_path)
        
        if size < 12288:
             sha256.update(data)
        else:
             sha256.update(data[:4096])
             sha256.update(data[size//2 : size//2 + 4096])
             sha256.update(data[-4096:])

        return f"{size}_{sha256.hexdigest()}"

    def _get_taxonomy_labels(self):
        ensure_taxonomy(self.db, self.config)
        release = current_release(self.db.conn)
        self.taxonomy_version = release["version"] if release else "legacy-unversioned"

        # Fetch all scientific names from taxonomy table
        cursor = self.db.conn.execute("SELECT scientific_name FROM taxonomy")
        all_labels = [row[0] for row in cursor.fetchall()]
        if self.taxonomy_version == VERSION:
            rows, _ = load_catalogue(Path(self.config.get('paths', {}).get('taxonomy_catalogue_path') or DEFAULT_CATALOGUE))
            ordered = [row['scientific_name'] for row in rows]
            if len(all_labels) == len(ordered) and set(all_labels) == set(ordered):
                all_labels = ordered
        logging.info(f"Loaded {len(all_labels)} total labels from DB.")
        return all_labels

    def _select_candidate_labels(self, location_tag: str):
        return list(self._select_candidates(location_tag).labels)

    def _select_candidates(self, location_tag: str):
        if not hasattr(self, '_region_selector'):
            self._region_selector = selector_from_config(self.all_labels, self.taxonomy_version, self.config)
            self._logged_regions = set()
        selection = self._region_selector.select(
            self.config.get('recognition', {}).get('region_filter'), location_tag)
        if (selection.metadata['effective_region'] == 'china'
                and self.config.get('recognition', {}).get('mode', 'local') == 'dongniao'):
            raise RegionFilterError('懂鸟不支持推理前限定候选；中国范围请使用 local 模式，或明确选择 global')
        key = (selection.metadata['effective_region'], selection.metadata['matched_foreign_word'])
        if key not in self._logged_regions:
            logging.info('Regional candidates: %s', json.dumps(selection.metadata, ensure_ascii=False))
            self._logged_regions.add(key)
        return selection

    def _init_recognizer(self):
        """
        Lazy load the recognizer to save resources if no birds are found.
        """
        rec_config = self.config['recognition']
        mode = rec_config.get('mode', 'local')
        hf_mirror = rec_config.get('hf_mirror')

        if mode == 'local':
            conf = rec_config.get('local', {})
            model_cache_dir = self.config.get('paths', {}).get('model_cache_dir') or 'data/models'
            cache_dir_path = Path(model_cache_dir)
            if not cache_dir_path.is_absolute():
                cache_dir_path = Path(PROJECT_ROOT) / cache_dir_path
            model_type = conf.get('model_type', 'bioclip-2')
            pool = getattr(self, 'model_pool', None)
            if pool is not None:
                self.recognizer = pool.get_recognizer(
                    model_type,
                    device=self.device,
                    hf_mirror=hf_mirror,
                    text_cache_dir=cache_dir_path / 'text_cache',
                    factory=LocalBirdRecognizer,
                )
            else:
                self.recognizer = LocalBirdRecognizer(
                    model_name=model_type,
                    device=self.device,
                    hf_mirror=hf_mirror,
                )
            self.recognizer.text_batch_size = conf.get('batch_size')
            self.recognizer.image_batch_size = getattr(self, 'inference_batch_size', 16)
            self.recognizer.text_cache_dir = cache_dir_path / 'text_cache'
            self.recognizer.stop_checker = self._should_stop
        elif mode == 'dongniao':
            conf = rec_config.get('dongniao', {})
            self.recognizer = DongniaoRecognizer(
                api_key=conf.get('key'),
                api_url=conf.get('url')
            )
        else:
            logging.error(f"Unknown recognition mode: {mode}")
            raise ValueError(f"Unknown recognition mode: {mode}")

        self._log_memory(f"after_recognizer_init mode={mode}")

    def _ensure_recognizer(self):
        """Thread-safe lazy initialization of recognizer with sticky error propagation."""
        if self.recognizer is not None:
            return
        lock = getattr(self, 'batch_lock', None)
        with (lock if lock is not None else nullcontext()):
            if self.recognizer is None:
                prev_error = getattr(self, '_recognizer_init_error', None)
                if prev_error is not None:
                    raise RuntimeError('Recognizer initialization previously failed in this run') from prev_error
                try:
                    self._init_recognizer()
                except Exception as exc:
                    self._recognizer_init_error = exc
                    raise

    def _predict_crops(self, image_paths, candidate_labels, top_k: int):
        """Run batch or single recognition with candidate-set validation."""
        allowed = None if isinstance(self.recognizer, DongniaoRecognizer) else set(candidate_labels)
        lock = getattr(self, '_recognizer_inference_lock', None)
        with (lock if lock is not None else nullcontext()):
            if hasattr(self.recognizer, 'predict_batch'):
                batch_results = self.recognizer.predict_batch(image_paths, candidate_labels, top_k=top_k)
            else:
                batch_results = [
                    self.recognizer.predict(p, candidate_labels, top_k=top_k)
                    for p in image_paths
                ]
        if len(batch_results) != len(image_paths) or any(not results for results in batch_results):
            raise RuntimeError('Recognition returned incomplete results')
        if allowed is not None:
            if any(result.get('scientific_name') not in allowed for results in batch_results for result in results):
                raise RuntimeError('Recognition returned a species outside the supplied candidate set')
        return batch_results

    def _recognize_batch(self, items, candidate_labels):
        if not items:
            return

        try:
            top_k = self.config.get('recognition', {}).get('top_k', 5)
            alt_threshold = self.config.get('recognition', {}).get('alternatives_threshold', 70)
            low_conf_threshold = self.config.get('recognition', {}).get('low_confidence_threshold', 60)

            raw_chunk = getattr(self, 'inference_batch_size', None)
            if raw_chunk is None:
                raw_chunk = self.config.get('recognition', {}).get('local', {}).get('inference_batch_size')
            chunk_size = max(1, int(raw_chunk or 16))

            self._log_memory(
                f"before_recognize_batch items={len(items)} chunk_size={chunk_size} labels={len(candidate_labels)}"
            )

            for offset in range(0, len(items), chunk_size):
                if self._should_stop():
                    raise RecognitionCancelledError("Pipeline stopped during batch recognition")

                chunk = items[offset : offset + chunk_size]
                image_paths = [item['crop_path'] for item in chunk]
                batch_results = self._predict_crops(image_paths, candidate_labels, top_k=top_k)

                for item, results in zip(chunk, batch_results):
                    if 'catalogue_detection' in item:
                        item['catalogue_detection']['result']['candidates'] = results
                    self._archive_item(item, results, alt_threshold, low_conf_threshold)

            self._log_memory(f"after_recognize_batch items={len(items)} labels={len(candidate_labels)}")
        except RecognitionCancelledError:
            for item in items:
                try: os.remove(item['crop_path'])
                except: pass
            raise
        except Exception as e:
            logging.error(f"Batch processing failed: {e}", exc_info=True)
            for item in items:
                try: os.remove(item['crop_path'])
                except: pass
            raise

    def _archive_item(self, item, results, alt_threshold, low_conf_threshold):
        entry = item['entry']
        meta = item['meta']
        temp_crop_path = item['crop_path']
        detections_len = item['detections_count']
        i_det = item['detection_index']
        img_width = item['width']
        img_height = item['height']
        file_hash = item['file_hash']
        quality_fields = self._quality_storage_fields(item.get('quality'))

        # Initialize default values
        is_low_conf = False
        cn_name = "Unknown"
        sci_name = "Unknown"
        user_comment = "No recognition results."
        candidates_data = []

        if not results:
            top_result = {"scientific_name": "Unknown", "confidence": 0.0}
        else:
            top_result = results[0]
            top_conf_pct = top_result['confidence'] * 100
            is_low_conf = top_conf_pct < low_conf_threshold
            
            comment_lines = []
            candidates_data = []
            
            show_alternatives = (top_conf_pct <= alt_threshold) or is_low_conf
            display_results = results if show_alternatives else [results[0]]

            for i, res in enumerate(results):
                r_sci = res.get('scientific_name') or 'Unknown'
                r_conf = res['confidence'] * 100
                r_info = self.db.get_bird_info(r_sci)
                r_cn = r_info['chinese_name'] if r_info else r_sci
                
                candidates_data.append({"sci": r_sci, "cn": r_cn, "score": res['confidence']})

                if i < len(display_results):
                    if i == 0:
                        prefix = "Top Match" if not is_low_conf else "Low Confidence Match"
                        comment_lines.append(f"{prefix}: {r_cn} ({r_sci}) - {r_conf:.1f}%")
                        if show_alternatives and len(results) > 1:
                            comment_lines.append("Alternatives:")
                    else:
                        comment_lines.append(f"{i}. {r_cn} ({r_sci}) - {r_conf:.1f}%")
            
            user_comment = "&#xa;".join(comment_lines)

        if is_low_conf:
            cn_name = "待确认鸟种"
            sci_name = "Uncertain"
        else:
            sci_name = top_result['scientific_name']
            bird_info = self.db.get_bird_info(sci_name)
            cn_name = bird_info['chinese_name'] if bird_info else sci_name
        
        confidence = top_result['confidence']
        
        # Generate Path
        gen_meta = {
            'captured_date': meta.get('captured_date', '00000000'),
            'location_tag': meta.get('location_tag', 'Unknown'),
            'primary_bird_cn': cn_name,
            'scientific_name': sci_name,
            'confidence_score': confidence,
            'source_structure': meta.get('source_structure', '.')
        }
        
        current_filename = entry.name
        if detections_len > 1:
            base = Path(entry.name).stem
            ext = Path(entry.name).suffix
            current_filename = f"{base}_{i_det+1}{ext}"

        if item.get('attempt_key'):
            # Preserve old outputs across sources, file versions and retries.
            current_filename = f"{Path(current_filename).stem}_{item['attempt_key']}{Path(current_filename).suffix}"

        final_path = self.path_generator.generate_path(gen_meta, current_filename)
        Path(final_path).parent.mkdir(parents=True, exist_ok=True)
        
        try:
            if is_low_conf:
                description = "Uncertain Bird (Low Confidence)"
                keywords = ["WingScribe", "LowConfidence", meta.get('location_tag')]
            else:
                description = f"{cn_name} ({sci_name})"
                keywords = [cn_name, sci_name, meta.get('location_tag'), "WingScribe"]

            # Filter out None values from keywords
            keywords = [k for k in keywords if k is not None]

            tags = {
                'ImageDescription': description,
                'XMP:Description': description,
                'XPTitle': description,
                'XPSubject': "",
                'Keywords': keywords,
                'UserComment': user_comment
            }
            
            # Store absolute paths for database
            photo_record = {
                'file_path': str(final_path),
                'filename': Path(final_path).name,
                'original_path': entry.path,
                'file_hash': file_hash,
                'captured_date': meta.get('captured_date'),
                'location_tag': meta.get('location_tag'),
                'primary_bird_cn': cn_name,
                'scientific_name': sci_name,
                'confidence_score': confidence,
                'label_source': 'automatic',
                'manual_verified_at': None,
                **quality_fields,
                'width': img_width,
                'height': img_height,
                'candidates_json': json.dumps(candidates_data, ensure_ascii=False)
            }
            publisher = getattr(self, 'archive_publisher', None)
            if publisher is not None:
                reuse_key = hashlib.sha256(json.dumps([
                    item['version_id'], item['reuse_context'], i_det, results, quality_fields, gen_meta
                ], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
                final_path = publisher.publish(temp_crop_path, final_path, photo_record, tags,
                    self.exif_writer, version_id=item['version_id'], reuse_key=reuse_key)
            else:
                # Legacy isolated callers without a catalogue publisher.
                import shutil
                shutil.move(temp_crop_path, final_path)
                if 'catalogue_detection' in item:
                    item['catalogue_detection']['output_path'] = str(Path(final_path).absolute())
                if self.exif_writer.write_metadata(str(final_path), tags) is False:
                    raise RuntimeError('Output metadata writing failed')
                self.db.add_photo_record(photo_record)
            if 'catalogue_detection' in item:
                item['catalogue_detection']['output_path'] = str(Path(final_path).absolute())
            if hasattr(self.db, 'delete_no_detection_placeholder'):
                self.db.delete_no_detection_placeholder(entry.path)
            
            log_name = cn_name if not is_low_conf else f"Uncertain ({top_result['scientific_name']})"
            # 根据日志等级决定输出详细程度
            if self.log_level == 'debug':
                logging.info(f"Processed: {entry.name} -> {log_name} ({confidence*100:.1f}%)")
            # 更新进度
            if getattr(self, 'catalogue', None) is None:
                self.processed_count += 1
                self._emit_progress()
            
        except Exception as e:
            logging.error(f"Failed to archive {entry.name}: {e}")
            # Log more details for debugging
            import traceback
            logging.debug(traceback.format_exc())
            raise

    @staticmethod
    def _quality_storage_fields(quality) -> dict:
        if not isinstance(quality, dict):
            return {"quality_score": None, "quality_details_json": None}
        score = quality.get("quality_score")
        try:
            normalized_score = float(score) if score is not None else None
        except (TypeError, ValueError):
            normalized_score = None
        return {
            "quality_score": normalized_score,
            "quality_details_json": json.dumps(quality, ensure_ascii=False, sort_keys=True),
        }

    def process_image(
        self,
        provider,
        entry,
        meta,
        *,
        precomputed_detections=None,
        skip_quality_reject: bool = False,
        skip_culling_rejected: bool = True,
        boxes_exif_oriented: bool = False,
    ):
        if getattr(self, 'catalogue', None) is not None:
            kwargs = dict(
                precomputed_detections=precomputed_detections,
                skip_quality_reject=skip_quality_reject,
                skip_culling_rejected=skip_culling_rejected,
                boxes_exif_oriented=boxes_exif_oriented,
            )
            if getattr(self, '_job_session', None) is None:
                with pipeline_job(self, {'mode': 'image', 'path': entry.path}):
                    return observe_image(self, provider, entry, meta, **kwargs)
            try:
                return observe_image(self, provider, entry, meta, **kwargs)
            finally:
                self.processed_count += 1
                self._emit_progress()
        return self._process_image(
            provider,
            entry,
            meta,
            precomputed_detections=precomputed_detections,
            skip_quality_reject=skip_quality_reject,
            boxes_exif_oriented=boxes_exif_oriented,
        )

    def _process_image(
        self,
        provider,
        entry,
        meta,
        observation=None,
        *,
        precomputed_detections=None,
        skip_quality_reject: bool = False,
        boxes_exif_oriented: bool = False,
    ):
        # 1. Deduplication
        size = Path(provider.get_local_path(entry.path)).stat().st_size if observation is not None else entry.size
        file_hash = self._calculate_file_hash(provider, entry.path, size)
        # Use in-memory set if available (much faster), otherwise fallback to database
        if observation is not None:
            pass  # Version/parameter deduplication already ran; keep distinct source locations.
        elif self.existing_hashes is not None:
            if file_hash in self.existing_hashes:
                logging.debug(f"Skipping duplicate (in-memory): {entry.name}")
                return
        elif self.db.check_hash_exists(file_hash):
            logging.debug(f"Skipping duplicate: {entry.name}")
            return

        local_source_path = provider.get_local_path(entry.path)
        if not local_source_path:
            raise RuntimeError('Source has no readable local path')

        # 2. Detect (Thread-safe if YOLO is) — reuse culling boxes when supplied.
        if precomputed_detections is not None:
            detections = [(list(box), float(score)) for box, score in precomputed_detections]
        else:
            try:
                det = self.detector
                processing_conf = self.config.get('processing', {})
                raw_fallback = processing_conf.get('fallback_detect_imgsz', 1280)
                fallback_imgsz = int(raw_fallback) if raw_fallback else 0
                if isinstance(det, BirdDetector):
                    detections = det.detect_with_fallback(
                        local_source_path,
                        confidence=processing_conf.get('confidence_threshold', 0.5),
                        fallback_imgsz=fallback_imgsz if fallback_imgsz > 0 else None,
                    )
                else:
                    detections = det.detect(local_source_path)
            except Exception as e:
                logging.error(f"Detection failed for {entry.name}: {e}")
                raise

        if not detections:
            if observation is not None:
                observation['outcome'] = 'no_detection'
            self._handle_no_detection(local_source_path, entry, meta, file_hash)
            return

        # Init recognizer if needed (double check locking if lazily init)
        self._ensure_recognizer()

        # 3. Candidate labels for this image only.
        location_tag = meta.get('location_tag', 'Unknown')
        candidates = self._select_candidate_labels(location_tag)

        # 4. Crop & recognize as an image-local batch.
        img_width, img_height = 0, 0
        try:
            from PIL import Image, ImageOps
            with Image.open(local_source_path) as tmp_img:
                if boxes_exif_oriented:
                    tmp_img = ImageOps.exif_transpose(tmp_img)
                img_width, img_height = tmp_img.size
        except: pass

        image_batch_items = []

        temp_root = Path(self.output_root) / "temp"
        temp_root.mkdir(parents=True, exist_ok=True)
        # Each invocation owns its crops until synchronous recognition finishes.
        with tempfile.TemporaryDirectory(prefix="image-", dir=temp_root) as image_temp_dir:
            for i, (box, score) in enumerate(detections):
                recorded = {'bbox': [float(v) for v in box], 'confidence': float(score), 'result': {}}
                if observation is not None:
                    observation['detections'].append(recorded)
                temp_crop_path = Path(image_temp_dir) / f"detection_{i}.jpg"

                crop_kwargs = {
                    'target_size': self.config['processing']['target_size'],
                    'padding': self.config['processing']['crop_padding'],
                }
                if boxes_exif_oriented:
                    crop_kwargs['exif_transpose'] = True
                success = ImageProcessor.crop_and_resize(
                    local_source_path, box, str(temp_crop_path), **crop_kwargs
                )

                if not success:
                    raise RuntimeError(f'Crop failed for detection {i}: {entry.name}')
                if success:
                    # 5. Quality evaluation. User-kept culling items bypass blur rejection.
                    should_process, quality_result = self._evaluate_crop_quality(
                        str(temp_crop_path),
                        detection_score=score,
                        box=box,
                        image_width=img_width,
                        image_height=img_height,
                        skip_reject=skip_quality_reject,
                    )
                    if not should_process:
                        recorded['result']['status'] = 'quality_filtered'
                        recorded['result']['quality'] = quality_result.to_dict() if quality_result else None
                        try:
                            os.remove(str(temp_crop_path))
                        except OSError:
                            pass
                        continue

                    batch_item = {
                        'entry': entry,
                        'meta': meta,
                        'crop_path': str(temp_crop_path),
                        'file_hash': file_hash,
                        'width': img_width,
                        'height': img_height,
                        'detection_index': i,
                        'detections_count': len(detections)
                    }
                    if quality_result is not None:
                        batch_item['quality'] = quality_result.to_dict()
                    if observation is not None:
                        recorded['result']['quality'] = batch_item.get('quality')
                        batch_item['catalogue_detection'] = recorded
                        batch_item['attempt_key'] = observation['attempt_key']
                        batch_item['version_id'] = observation['version_id']
                        batch_item['reuse_context'] = observation['reuse_context']
                    image_batch_items.append(batch_item)

            self._recognize_batch(image_batch_items, candidates)
            if observation is not None:
                observation['outcome'] = 'succeeded' if image_batch_items else 'quality_filtered'

    def _handle_no_detection(self, local_source_path: str, entry, meta: dict, file_hash: str) -> None:
        """Safely persist missed detections into gallery without polluting archive outputs or species stats."""
        processing_conf = self.config.get('processing', {})
        policy = processing_conf.get('no_detection_policy', 'record_with_hint')
        if policy not in {'record_with_hint', 'record_only', 'skip'}:
            logging.warning(
                "Unknown processing.no_detection_policy=%r; falling back to record_with_hint",
                policy,
            )
            policy = 'record_with_hint'

        if policy == 'skip':
            return
        if not (hasattr(self.db, 'upsert_no_detection_photo') or hasattr(self.db, 'add_photo_record')):
            return

        img_width, img_height = 0, 0
        try:
            from PIL import Image, ImageOps
            with Image.open(local_source_path) as tmp_img:
                tmp_img = ImageOps.exif_transpose(tmp_img)
                img_width, img_height = tmp_img.size
        except Exception:
            pass

        candidates_data = []
        quality_fields = {'quality_score': None, 'quality_details_json': None}
        if policy == 'record_with_hint':
            temp_root = (
                Path(self.output_root) / "temp"
                if getattr(self, 'output_root', '')
                else Path(tempfile.gettempdir()) / "wingscribe-temp"
            )
            temp_root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="hint-", dir=temp_root) as hint_dir:
                temp_crop_path = Path(hint_dir) / "center_hint.jpg"
                target_size = int(processing_conf.get('target_size', 640) or 640)
                if ImageProcessor.crop_center_region(
                    local_source_path,
                    str(temp_crop_path),
                    ratio=0.6,
                    target_size=target_size,
                    exif_transpose=True,
                ):
                    quality_mode = processing_conf.get('quality_mode', 'score_only')
                    if quality_mode != 'disabled':
                        try:
                            q_res = QualityEvaluator.evaluate(
                                str(temp_crop_path),
                                detector_confidence=0.0,
                                bird_pixel_ratio=0.36,
                            )
                            quality_fields = self._quality_storage_fields(q_res.to_dict())
                        except Exception as exc:
                            logging.debug("Quality evaluation skipped for hint crop %s: %s", entry.name, exc)

                    try:
                        self._ensure_recognizer()
                        location_tag = meta.get('location_tag', 'Unknown')
                        candidates = self._select_candidate_labels(location_tag)
                        top_k = int(self.config.get('recognition', {}).get('top_k', 5) or 5)
                        results = self._predict_crops([str(temp_crop_path)], candidates, top_k=top_k)[0]
                        for res in results:
                            r_sci = res.get('scientific_name') or 'Unknown'
                            r_info = self.db.get_bird_info(r_sci) if hasattr(self.db, 'get_bird_info') else None
                            r_cn = r_info['chinese_name'] if r_info else r_sci
                            candidates_data.append({
                                'sci': r_sci,
                                'cn': r_cn,
                                'score': float(res['confidence']),
                                'source': 'center_crop_hint',
                            })
                    except RecognitionCancelledError:
                        raise
                    except Exception as exc:
                        logging.warning(
                            "Center-crop hint recognition failed for %s (still recording photo safely): %s",
                            entry.name,
                            exc,
                        )

        photo_record = {
            'file_path': '',
            'filename': entry.name,
            'original_path': entry.path,
            'file_hash': file_hash,
            'captured_date': meta.get('captured_date'),
            'location_tag': meta.get('location_tag'),
            'primary_bird_cn': '未检测到鸟类',
            'scientific_name': 'NoDetection',
            'confidence_score': 0.0,
            'label_source': 'no_detection',
            'manual_verified_at': None,
            **quality_fields,
            'width': img_width,
            'height': img_height,
            'candidates_json': json.dumps(candidates_data, ensure_ascii=False),
        }
        if hasattr(self.db, 'upsert_no_detection_photo'):
            self.db.upsert_no_detection_photo(photo_record)
        else:
            self.db.add_photo_record(photo_record)

    def _evaluate_crop_quality(
        self,
        crop_path: str,
        *,
        detection_score: float,
        box,
        image_width: int,
        image_height: int,
        skip_reject: bool = False,
    ) -> tuple[bool, QualityResult | None]:
        processing_config = self.config.get('processing', {})
        quality_mode = processing_config.get('quality_mode', 'score_only')
        if quality_mode not in {'legacy_reject', 'score_only', 'disabled'}:
            logging.warning(
                "Unknown processing.quality_mode=%r; falling back to score_only",
                quality_mode,
            )
            quality_mode = 'score_only'

        if quality_mode == 'disabled':
            return True, None

        blur_threshold = processing_config.get('blur_threshold', 40.0)
        if quality_mode == 'legacy_reject' and blur_threshold <= 0:
            return True, None

        bird_pixel_ratio = self._calculate_bird_pixel_ratio(box, image_width, image_height)
        result = QualityEvaluator.evaluate(
            crop_path,
            detector_confidence=detection_score,
            bird_pixel_ratio=bird_pixel_ratio,
        )

        if quality_mode == 'score_only':
            logging.debug(
                "[Quality] score=%.3f blur_score=%.1f valid=%s - %s",
                result.quality_score,
                result.laplacian_variance,
                result.valid,
                Path(crop_path).name,
            )
            return True, result

        if result.laplacian_variance < blur_threshold and not skip_reject:
            logging.info(
                "[Quality] blur_score=%.1f < %s SKIP - %s",
                result.laplacian_variance,
                blur_threshold,
                Path(crop_path).name,
            )
            return False, result
        return True, result

    @staticmethod
    def _calculate_bird_pixel_ratio(box, image_width: int, image_height: int) -> float | None:
        if image_width <= 0 or image_height <= 0 or box is None or len(box) < 4:
            return None
        x1, y1, x2, y2 = (float(value) for value in box[:4])
        clipped_width = max(0.0, min(x2, image_width) - max(x1, 0.0))
        clipped_height = max(0.0, min(y2, image_height) - max(y1, 0.0))
        return (clipped_width * clipped_height) / (image_width * image_height)

    def run(self, start_date: str = None, end_date: str = None, existing_hashes: set = None):
        with pipeline_job(self, {'mode': 'dates', 'start_date': start_date, 'end_date': end_date}):
            self._recognizer_init_error = None
            return self._run_dates(start_date, end_date, existing_hashes)

    def _record_scan_failure(self, provider, path_str, exc, failures):
        message = f'Cannot scan {path_str}: {exc}'
        failures.append(message)
        logging.error(message)
        catalogue = getattr(self, 'catalogue', None)
        root = Path(provider.base_dir)
        scope = Path(path_str)
        if catalogue is None:
            return
        # This only updates logical DB scope. Resolving an offline NAS path may
        # itself fail, so do not require filesystem IO to retain its failure.
        try:
            relative = scope.relative_to(root).as_posix()
        except ValueError:
            return
        # A failed enumeration proves neither deletion nor photo readability.
        availability = 'unavailable' if isinstance(exc, FileNotFoundError) else 'unknown'
        with catalogue.transaction() as tx:
            source = tx.register_source(str(root.absolute()))
            tx.set_assets_availability(source, availability, '' if relative == '.' else relative)

    def _scan_with_failures(self, provider, path_str, iterator, failures):
        try:
            yield from iterator
        except (OSError, SecurityViolationError) as exc:
            self._record_scan_failure(provider, path_str, exc, failures)

    def _source_exists(self, provider, path_str, failures):
        try:
            if provider.exists(path_str):
                return True
            exc = FileNotFoundError(path_str)
        except OSError as error:
            exc = error
        self._record_scan_failure(provider, path_str, exc, failures)
        return False

    def _run_dates(self, start_date=None, end_date=None, existing_hashes=None):
        t_start = time.time()
        start_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        processed_count = 0
        failures = []
        stop_requested = False

        # Use provided hashes or load from database
        if existing_hashes is not None:
            self.existing_hashes = existing_hashes
            logging.info(f"Using provided existing_hashes set with {len(existing_hashes)} entries")
        elif self.existing_hashes is None:
            # Lazy load from database on first run
            logging.info("Loading existing hashes from database...")
            self.existing_hashes = self.db.get_all_hashes()
            logging.info(f"Loaded {len(self.existing_hashes)} existing hashes from database")

        if start_date:
            logging.info(f"Pipeline Filter: Range [{start_date} - {end_date or 'Max'}]")

        sources = self.config['paths'].get('sources', [])
        # Fallback for old config
        if not sources and 'raw_dir' in self.config['paths']:
             sources = [{'path': self.config['paths']['raw_dir'], 'recursive': False}]

        # source.path is now always absolute (required), no conversion needed

        self.total_files = self.processed_count = 0
        self._reset_run_summary()
        phase_callback = getattr(self, '_phase_callback', None)
        if phase_callback:
            phase_callback('scanning')
        batches = []
        for source in sources:
            if self._should_stop():
                stop_requested = True
                logging.info("Stop requested before scanning next source, stopping pipeline submission")
                break

            if not source.get('enabled', True):
                continue

            path_str = source['path']
            recursive = source.get('recursive', True)
            structure_pattern = source.get('structure_pattern', None)

            logging.info(f"Scanning source: {path_str} (Recursive: {recursive})")

            # 使用 LocalProvider 替代 fs_manager
            provider = LocalProvider(base_dir=path_str)
            provider.strict = True
            if not self._source_exists(provider, path_str, failures):
                continue

            source_root_abs = Path(provider.get_local_path(path_str))
            parser = PathParser(source_root_abs, structure_pattern)

            # Get output directory to exclude from scanning (use pre-resolved absolute path)
            exclude_dirs = [self.output_root] if self.output_root else []

            iterator = []
            if recursive and (start_date or end_date):
                scanner = SmartScanner(source_root_abs, start_date, end_date, exclude_dirs)
                scanner.stop_checker = self._should_stop
                iterator = scanner.scan(source_root_abs)
            elif recursive:
                iterator = self._scan_folder_recursive(provider, path_str)
            else:
                iterator = provider.list_dir(path_str, recursive=False)

            # 收集有效的图片文件并统计总数
            valid_entries = []
            for entry in self._scan_with_failures(provider, path_str, iterator, failures):
                if self._should_stop():
                    stop_requested = True
                    break
                is_dir = entry.is_dir() if callable(entry.is_dir) else entry.is_dir
                if is_dir: continue

                entry_name = entry.name
                entry_path = entry.path

                # Skip files in output directory
                if self.output_root:
                    try:
                        entry_path_obj = Path(entry_path)
                        output_path_obj = Path(self.output_root)
                        if is_within_directory(entry_path_obj, output_path_obj):
                            logging.debug(f"Skipping output file: {entry_name}")
                            continue
                    except:
                        pass

                if not entry_name.lower().endswith(('.jpg', '.jpeg')):
                    continue

                valid_entries.append((entry, entry_path))

            selected = []
            for entry, entry_path in valid_entries:
                if self._should_stop():
                    stop_requested = True
                    break
                meta = parser.parse(entry_path)
                c_date = meta.get('captured_date')
                if start_date and c_date and int(c_date) < int(start_date):
                    continue
                if end_date and c_date and int(c_date) > int(end_date):
                    continue
                selected.append((entry, entry_path, meta))
            valid_entries = selected
            batches.append((provider, parser, valid_entries))

        self.total_files = sum(len(entries) for _, _, entries in batches)
        if phase_callback and not self._should_stop():
            phase_callback('processing')
        self._emit_progress()
        # Keep one model owner and at most four submitted photos.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix=getattr(self, "worker_thread_prefix", "wingscribe-photo")) as executor:
            futures = []
            for provider, parser, valid_entries in batches:
                for entry, entry_path, meta in valid_entries:
                    if self._should_stop():
                        stop_requested = True
                        logging.info("Stop requested, stopping new task submission")
                        break

                    if not hasattr(entry, 'size'):
                        class Adapter:
                            def __init__(self, e):
                                self.path = e.path
                                self.name = e.name
                                self.size = 0  # Actual stat belongs inside the observed worker.
                        entry_obj = Adapter(entry)
                    else:
                        entry_obj = entry
                        
                    processed_count += 1
                    # Submit task to pool
                    futures.append(executor.submit(self.process_image, provider, entry_obj, meta))
                    
                    # Prevent memory explosion from too many futures
                    if len(futures) >= 4:
                        done, not_done = wait(futures, return_when=FIRST_COMPLETED)
                        for future in done:
                            try:
                                future.result()
                            except Exception as exc:
                                failures.append(str(exc))
                        futures = list(not_done)

                if stop_requested:
                    break

            # Wait for all tasks to complete
            if futures:
                wait(futures)
                for future in futures:
                    try:
                        future.result()
                    except Exception as exc:
                        failures.append(str(exc))

        stop_requested = stop_requested or self._should_stop()
        t_end = time.time()
        duration = t_end - t_start
        end_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        self.db.add_scan_history({
            'start_time': start_time_str,
            'end_time': end_time_str,
            'range_start': start_date or "All",
            'range_end': end_date or "All",
            'processed_count': processed_count,
            'duration_seconds': round(duration, 2),
            'status': 'Failed' if failures else ('Stopped' if stop_requested else 'Completed')
        })
        if failures:
            raise RuntimeError(f"{len(failures)} photo task(s) failed; first error: {failures[0]}")
        if stop_requested:
            logging.info(self._format_summary_line("Pipeline stopped by request", processed_count, duration))
        else:
            logging.info(self._format_summary_line("Pipeline completed", processed_count, duration))

    def run_by_folders(self, folder_paths: list, recursive: bool = True, excluded_paths=None):
        selection = FolderSelection(folder_paths, excluded_paths, recursive=recursive)
        parameters = {'mode': 'folders', 'paths': selection.paths, 'recursive': recursive}
        if selection.excluded_paths:
            parameters['excluded_paths'] = selection.excluded_paths
        with pipeline_job(self, parameters):
            self._recognizer_init_error = None
            return self._run_folders(selection.paths, recursive, selection.excluded_paths)

    def run_from_culling(self, items: list[dict], snapshot_id: str | None = None):
        with pipeline_job(self, {'mode': 'culling', 'snapshot_id': snapshot_id, 'count': len(items)}):
            self._recognizer_init_error = None
            return self._run_from_culling(items, snapshot_id=snapshot_id)

    def _run_from_culling(self, items: list[dict], snapshot_id: str | None = None):
        t_start = time.time()
        start_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        processed_count = 0
        failures = []
        stop_requested = False

        if self.existing_hashes is None:
            logging.info("Loading existing hashes from database...")
            self.existing_hashes = self.db.get_all_hashes()
            logging.info(f"Loaded {len(self.existing_hashes)} existing hashes from database")

        configured_sources = [
            s for s in self.config.get('paths', {}).get('sources', [])
            if s.get('enabled', True) and s.get('path')
        ]
        providers_by_root = {}
        parsers_by_root = {}

        class _EntryAdapter:
            def __init__(self, file_path: Path):
                self.path = str(file_path)
                self.name = file_path.name
                self.size = 0

        self.total_files = len(items)
        self._reset_run_summary()
        self._emit_progress()

        with ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=getattr(self, "worker_thread_prefix", "wingscribe-photo"),
        ) as executor:
            futures = []
            for item in items:
                if self._should_stop():
                    stop_requested = True
                    logging.info("Stop requested during culling archive submission")
                    break

                source_root = str(Path(item['source_root']).resolve())
                file_path = Path(item['file_path']).resolve()
                if source_root not in providers_by_root:
                    provider = LocalProvider(base_dir=source_root)
                    provider.strict = True
                    providers_by_root[source_root] = provider
                    structure_pattern = None
                    for src in configured_sources:
                        try:
                            if str(Path(src['path']).resolve()) == source_root or is_within_directory(source_root, src['path']):
                                structure_pattern = src.get('structure_pattern')
                                break
                        except OSError:
                            continue
                    parsers_by_root[source_root] = PathParser(Path(source_root), structure_pattern)

                provider = providers_by_root[source_root]
                parser = parsers_by_root[source_root]
                meta = parser.parse(str(file_path))
                entry_obj = _EntryAdapter(file_path)

                raw_boxes = item.get('precomputed_boxes')
                detections = (
                    [(list(map(float, box)), 1.0) for box in raw_boxes]
                    if raw_boxes
                    else None
                )

                processed_count += 1
                futures.append(
                    executor.submit(
                        self.process_image,
                        provider,
                        entry_obj,
                        meta,
                        precomputed_detections=detections,
                        skip_quality_reject=True,
                        skip_culling_rejected=False,
                        boxes_exif_oriented=detections is not None,
                    )
                )

                if len(futures) >= 4:
                    done, not_done = wait(futures, return_when=FIRST_COMPLETED)
                    for future in done:
                        try:
                            future.result()
                        except Exception as exc:
                            failures.append(str(exc))
                    futures = list(not_done)

            if futures:
                wait(futures)
                for future in futures:
                    try:
                        future.result()
                    except Exception as exc:
                        failures.append(str(exc))

        stop_requested = stop_requested or self._should_stop()
        duration = time.time() - t_start
        end_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.db.add_scan_history({
            'start_time': start_time_str,
            'end_time': end_time_str,
            'range_start': f"Culling: {len(items)} kept",
            'range_end': f"Snapshot: {snapshot_id[:8]}" if snapshot_id else "Culling",
            'processed_count': processed_count,
            'duration_seconds': round(duration, 2),
            'status': 'Failed' if failures else ('Stopped' if stop_requested else 'Completed'),
        })
        if failures:
            raise RuntimeError(f"{len(failures)} photo task(s) failed; first error: {failures[0]}")
        if stop_requested:
            logging.info(self._format_summary_line("Culling archive stopped by request", processed_count, duration))
        else:
            logging.info(self._format_summary_line("Culling archive completed", processed_count, duration))

    def _run_folders(self, folder_paths, recursive=True, excluded_paths=None):
        """
        Run pipeline for specific folders only, ignoring date range filters.

        Args:
            folder_paths: List of folder paths (now always absolute)
            recursive: If True, scan subdirectories recursively
        """
        t_start = time.time()
        start_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        processed_count = 0
        failures = []
        stop_requested = False

        # Ensure existing_hashes is loaded
        if self.existing_hashes is None:
            logging.info("Loading existing hashes from database...")
            self.existing_hashes = self.db.get_all_hashes()
            logging.info(f"Loaded {len(self.existing_hashes)} existing hashes from database")

        logging.info(f"Running pipeline for folders: {folder_paths} (recursive={recursive})")

        # Get configured sources to find the correct source_root for PathParser
        sources = self.config.get('paths', {}).get('sources', [])
        source_roots = {}  # Map: resolved source path -> PathParser source_root

        for source in sources:
            if not source.get('enabled', True):
                continue
            path_str = source.get('path', '')
            if path_str:
                source_roots[path_str] = path_str  # Use source root itself as source_root for PathParser

        # If no sources configured, fall back to source_dir
        if not source_roots:
            source_roots = {self.source_dir: self.source_dir}

        # folder_paths are now always absolute, no resolution needed
        selection = FolderSelection(folder_paths, excluded_paths, recursive=recursive)
        resolved_paths = selection.paths
        if selection.excluded_paths:
            logging.info('Excluded folder subtrees: %s', selection.excluded_paths)

        self.total_files = self.processed_count = 0
        self._reset_run_summary()
        phase_callback = getattr(self, '_phase_callback', None)
        if phase_callback:
            phase_callback('scanning')
        batches = []
        for path_str in resolved_paths:
            if self._should_stop():
                stop_requested = True
                logging.info("Stop requested before scanning next folder, stopping pipeline submission")
                break

            # Find the correct source_root and structure_pattern for PathParser
            # Use the longest matching source root
            source_root_abs = None
            structure_pattern = None
            for src in sorted(
                [s for s in sources if s.get('enabled', True) and s.get('path')],
                key=lambda s: len(Path(s['path']).parts),
                reverse=True,
            ):
                if is_within_directory(path_str, src['path']):
                    source_root_abs = Path(src['path'])
                    structure_pattern = src.get('structure_pattern')
                    break

            if source_root_abs is None:
                for src_root in sorted(source_roots, key=lambda root: len(Path(root).parts), reverse=True):
                    if src_root and is_within_directory(path_str, src_root):
                        source_root_abs = Path(src_root)
                        break

            if source_root_abs is None:
                # Fallback: use source_dir or path_str itself
                source_root_abs = Path(self.source_dir) if self.source_dir else Path(path_str)

            provider = LocalProvider(base_dir=str(source_root_abs))
            provider.strict = True
            if not self._source_exists(provider, path_str, failures):
                continue

            parser = PathParser(source_root_abs, structure_pattern)

            # Get output directory to exclude
            exclude_dirs = [self.output_root] if self.output_root else []

            logging.info(f"Scanning folder: {path_str} (Recursive: {recursive}, source_root: {source_root_abs})")

            # List files in folder (recursive or not)
            if recursive:
                iterator = (self._scan_folder_recursive(provider, path_str, selection=selection)
                            if selection.excluded_paths else self._scan_folder_recursive(provider, path_str))
            else:
                iterator = provider.list_dir(path_str, recursive=False)

            # 收集有效的图片文件
            valid_entries = []
            for entry in self._scan_with_failures(provider, path_str, iterator, failures):
                if self._should_stop():
                    stop_requested = True
                    break
                is_dir = entry.is_dir() if callable(entry.is_dir) else entry.is_dir
                if is_dir:
                    continue

                entry_name = entry.name
                entry_path = entry.path

                # Skip files in output directory
                if self.output_root:
                    try:
                        entry_path_obj = Path(entry_path)
                        output_path_obj = Path(self.output_root)
                        if is_within_directory(entry_path_obj, output_path_obj):
                            logging.debug(f"Skipping output file: {entry_name}")
                            continue
                    except:
                        pass

                if not entry_name.lower().endswith(('.jpg', '.jpeg')):
                    continue

                valid_entries.append((entry, entry_path))

            valid_entries = [(entry, entry_path, None) for entry, entry_path in valid_entries]
            batches.append((provider, parser, valid_entries))

        self.total_files = sum(len(entries) for _, _, entries in batches)
        if phase_callback and not self._should_stop():
            phase_callback('processing')
        self._emit_progress()
        # Keep one model owner and at most four submitted photos.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix=getattr(self, "worker_thread_prefix", "wingscribe-photo")) as executor:
            futures = []
            for provider, parser, valid_entries in batches:
                for entry, entry_path, meta in valid_entries:
                    if self._should_stop():
                        stop_requested = True
                        logging.info("Stop requested, stopping new task submission")
                        break

                    # Parse path metadata (without date filtering)
                    meta = parser.parse(entry_path)

                    if not hasattr(entry, 'size'):
                        class Adapter:
                            def __init__(self, e):
                                self.path = e.path
                                self.name = e.name
                                self.size = 0  # Actual stat belongs inside the observed worker.
                        entry_obj = Adapter(entry)
                    else:
                        entry_obj = entry

                    processed_count += 1
                    # Submit task to pool
                    futures.append(executor.submit(self.process_image, provider, entry_obj, meta))

                    # Prevent memory explosion
                    if len(futures) >= 4:
                        done, not_done = wait(futures, return_when=FIRST_COMPLETED)
                        for future in done:
                            try:
                                future.result()
                            except Exception as exc:
                                failures.append(str(exc))
                        futures = list(not_done)

                if stop_requested:
                    break

            # Wait for all tasks to complete
            if futures:
                wait(futures)
                for future in futures:
                    try:
                        future.result()
                    except Exception as exc:
                        failures.append(str(exc))

        stop_requested = stop_requested or self._should_stop()
        t_end = time.time()
        duration = t_end - t_start
        end_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        self.db.add_scan_history({
            'start_time': start_time_str,
            'end_time': end_time_str,
            'range_start': "Folders: " + ",".join(folder_paths),
            'range_end': "",
            'processed_count': processed_count,
            'duration_seconds': round(duration, 2),
            'status': 'Failed' if failures else ('Stopped' if stop_requested else 'Completed')
        })
        if failures:
            raise RuntimeError(f"{len(failures)} photo task(s) failed; first error: {failures[0]}")
        if stop_requested:
            logging.info(self._format_summary_line("Pipeline (by folders) stopped by request", processed_count, duration))
        else:
            logging.info(self._format_summary_line("Pipeline (by folders) completed", processed_count, duration))

    def _scan_folder_recursive(self, provider, folder_path: str, selection=None):
        """
        Recursively scan a folder, excluding output directories.
        Yields file entries.
        """
        exclude_dirs = [self.output_root] if self.output_root else []

        if selection is not None and not selection.includes(folder_path):
            return

        try:
            for entry in provider.list_dir(folder_path, recursive=False):
                if self._should_stop():
                    return
                is_dir = entry.is_dir() if callable(entry.is_dir) else entry.is_dir

                if is_dir:
                    # Check if should exclude
                    entry_path = str(Path(entry.path))
                    if selection is not None and not selection.includes(entry_path):
                        # A re-included descendant is scanned separately as an
                        # explicit root; never enumerate its excluded siblings.
                        continue
                    should_exclude = False
                    if exclude_dirs:
                        for excl in exclude_dirs:
                            if is_within_directory(entry_path, excl):
                                should_exclude = True
                                break

                    if should_exclude:
                        continue

                    # Recursively scan subfolder
                    if selection is None:
                        yield from self._scan_folder_recursive(provider, entry.path)
                    else:
                        yield from self._scan_folder_recursive(provider, entry.path, selection=selection)
                else:
                    yield entry
        except Exception as e:
            logging.warning(f"Error scanning folder {folder_path}: {e}")
            raise

def _parse_yyyymmdd(value: str) -> str:
    if len(value) != 8 or not value.isdigit():
        raise argparse.ArgumentTypeError(f"Expected date in YYYYMMDD format, got: {value!r}")
    try:
        datetime.strptime(value, "%Y%m%d")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid calendar date {value!r}: {exc}") from exc
    return value


def parse_cli_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="WingScribe Batch Bird Processing Pipeline")
    parser.add_argument("--config", default="config/settings.yaml", help="Path to settings YAML file")
    parser.add_argument("--start-date", type=_parse_yyyymmdd, default=None, help="Filter start date (YYYYMMDD)")
    parser.add_argument("--end-date", type=_parse_yyyymmdd, default=None, help="Filter end date (YYYYMMDD)")
    parser.add_argument("--folders", nargs="+", default=None, help="Run only on specific folder path(s)")
    parser.add_argument("--no-recursive", action="store_true", help="Disable recursive scanning for --folders")
    parser.add_argument("--skip-check", action="store_true", help="Skip pre-run system dependency checks")
    args = parser.parse_args(argv)

    if args.folders and (args.start_date or args.end_date):
        parser.error("--folders cannot be combined with --start-date or --end-date")
    if args.start_date and args.end_date and args.start_date > args.end_date:
        parser.error("--start-date must not be after --end-date")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_cli_args(argv)
    config = load_config(args.config)

    if not args.skip_check and not check_system_dependencies(config):
        logging.error("System check failed. Please fix the issues above and restart.")
        return 1

    runner = WingScribePipeline(args.config)
    try:
        if args.folders:
            resolved_folders = [str(Path(folder).resolve()) for folder in args.folders]
            runner.run_by_folders(resolved_folders, recursive=not args.no_recursive)
        else:
            runner.run(start_date=args.start_date, end_date=args.end_date)
    finally:
        if getattr(runner, "db", None) is not None:
            runner.db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
