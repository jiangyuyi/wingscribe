from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import threading

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from src.core.processor import ImageProcessor
from src.metadata.ioc_manager import IOCManager
from src.pipeline_runner import WingScribePipeline
from src.storage.archive_publication import ArchivePublisher
from src.storage.catalogue import AssetCatalogue
from src.web.app import create_app


def _make_app(tmp_path: Path):
    root = tmp_path / "source"
    day_dir = root / "20261130park"
    day_dir.mkdir(parents=True)
    Image.new("RGB", (200, 160), (110, 140, 110)).save(day_dir / "keep_bird.jpg")
    Image.new("RGB", (200, 160), (90, 90, 90)).save(day_dir / "reject_bird.jpg")
    Image.new("RGB", (200, 160), (130, 130, 130)).save(day_dir / "undecided_bird.jpg")

    output_dir = tmp_path / "output"
    db_path = tmp_path / "db.sqlite"
    app = create_app(
        tmp_path,
        config_override={
            "paths": {
                "sources": [{"path": str(root), "enabled": True, "recursive": True}],
                "output": {"root_dir": str(output_dir), "structure_pattern": "{species_cn}/{filename}"},
                "db_path": str(db_path),
            },
            "processing": {
                "yolo_model": "yolo26n.pt",
                "device": "cpu",
                "target_size": 128,
                "crop_padding": 5,
                "quality_mode": "legacy_reject",
                "blur_threshold": 999999.0,  # Intentionally extreme to verify culling bypasses blur_threshold
            },
        },
    )
    app.state.culling.detector_factory = lambda: (lambda frame: [[20.0, 20.0, 160.0, 140.0]], {"test": "bridge-v1"})
    return app, root, output_dir, db_path


def _run_culling_analysis(app, client):
    resp = client.post("/api/culling/start", json={"source": 0})
    assert resp.status_code == 202
    app.state.culling.thread.join(timeout=15)
    assert not app.state.culling.thread.is_alive()
    status = client.get("/api/culling/status").json()
    assert status["current"]["error"] is None
    assert status["jobs"][0]["status"] == "completed"
    return status["jobs"][0]["snapshot_id"]


def _build_lightweight_pipeline(db_path: Path, config_override: dict, detect_mock=None):
    from src.core.io.path_generator import PathGenerator

    p = WingScribePipeline.__new__(WingScribePipeline)
    p.config = {
        "paths": config_override["paths"],
        "processing": config_override["processing"],
        "recognition": {
            "mode": "local",
            "region_filter": "global",
            "top_k": 3,
            "alternatives_threshold": 70,
            "low_confidence_threshold": 60,
            "write_back_to_exif": False,
            "local": {"model_type": "bioclip-2"},
        },
        "web": {"log_level": "info"},
    }
    p.source_dir = config_override["paths"]["sources"][0]["path"]
    p.output_root = config_override["paths"]["output"]["root_dir"]
    p.db = IOCManager(str(db_path))
    p.db.conn.execute(
        "INSERT OR IGNORE INTO taxonomy (scientific_name, chinese_name, english_name) VALUES (?, ?, ?)",
        ("Passer montanus", "麻雀", "Eurasian Tree Sparrow"),
    )
    p.db.conn.commit()
    p.catalogue = AssetCatalogue(db_path)
    p.catalogue.initialize(backup_dir=db_path.parent / "backups")
    p.archive_publisher = ArchivePublisher(p.catalogue, p.db, p.output_root)
    p.taxonomy_version = "AviList-v2025b"
    p.all_labels = ["Passer montanus"]
    p.china_allowlist = set()
    p.foreign_countries = set()
    p.existing_hashes = set()
    p.batch_lock = threading.Lock()
    p._detector_lock = threading.Lock()
    p._detector_loaded = True
    p._detector = SimpleNamespace(detect=detect_mock or Mock(return_value=[([10.0, 10.0, 120.0, 120.0], 0.92)]))
    p.recognizer = SimpleNamespace(
        predict_batch=lambda paths, labels, top_k=3: [
            [{"scientific_name": "Passer montanus", "confidence": 0.96}] for _ in paths
        ]
    )
    p.exif_writer = SimpleNamespace(write_metadata=lambda *args, **kwargs: True)
    p.path_generator = PathGenerator("{species_cn}/{filename}", p.output_root)
    p.log_level = "info"
    p.total_files = 0
    p.processed_count = 0
    p._progress_callback = None
    p._stop_checker = None
    p._job_session = None
    p.job_id = None
    p.task_request_key = "test-req"
    p._job_callback = None
    return p


def test_culling_archive_bridge_archives_only_keep_reuses_boxes_and_skips_blur_filter(tmp_path, monkeypatch):
    app, _root, _out, db_path = _make_app(tmp_path)
    detect_mock = Mock(side_effect=AssertionError("YOLO detector should NOT be called when culling boxes exist"))

    def fake_pipeline(_config_path, init_timeout=120, config_override=None):
        return _build_lightweight_pipeline(db_path, app.state.runtime.config, detect_mock=detect_mock)

    monkeypatch.setattr("src.web.task_manager.WingScribePipeline", fake_pipeline)

    with TestClient(app) as client:
        sid = _run_culling_analysis(app, client)
        snap = client.get(f"/api/culling/snapshots/{sid}").json()
        by_name = {item["filename"]: snap["version_map"][key] for key, item in snap["report"]["items"].items()}

        assert client.post(f"/api/culling/snapshots/{sid}/decisions/{by_name['keep_bird.jpg']}", json={"decision": "keep"}).status_code == 200
        assert client.post(f"/api/culling/snapshots/{sid}/decisions/{by_name['reject_bird.jpg']}", json={"decision": "reject"}).status_code == 200

        # DB row lookup for keep photo confirms precomputed boxes reuse
        res = client.post(f"/api/culling/snapshots/{sid}/archive", json={})
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "started"
        assert body["count"] == 1

        app.state.runtime.task_manager.wait()
        task_state = app.state.runtime.task_manager.snapshot()
        assert task_state["state"] == "completed", task_state["error"]
        assert detect_mock.call_count == 0

        photos = client.get("/api/stats").json()
        assert photos["total_photos"] == 1

        mgr = IOCManager(str(db_path))
        rows = mgr.conn.execute("SELECT filename, original_path FROM photos").fetchall()
        mgr.close()
        assert len(rows) == 1
        assert "keep_bird" in rows[0]["original_path"]


def test_culling_archive_bridge_uses_subject_override_and_error_guards(tmp_path):
    app, root, _out, _db_path = _make_app(tmp_path)
    app.state.culling.detector_factory = lambda: (
        lambda frame: [[10.0, 10.0, 90.0, 90.0], [100.0, 20.0, 190.0, 140.0]],
        {"test": "multi-box"},
    )
    with TestClient(app) as client:
        sid = _run_culling_analysis(app, client)

        # 0 kept -> 400
        assert client.post(f"/api/culling/snapshots/{sid}/archive", json={}).status_code == 400
        assert client.post("/api/culling/snapshots/missing/archive", json={}).status_code == 404
        assert client.post(
            f"/api/culling/snapshots/{sid}/archive",
            json={},
            headers={"Origin": "https://evil.example"},
        ).status_code == 403

        snap = client.get(f"/api/culling/snapshots/{sid}").json()
        first_vid = next(iter(snap["version_map"].values()))
        client.post(f"/api/culling/snapshots/{sid}/decisions/{first_vid}", json={"decision": "keep"})

        # Change subject to box index 1
        sub_res = client.post(
            f"/api/culling/snapshots/{sid}/subject",
            json={"request_key": "subj-1", "version_id": first_vid, "detection_index": 1},
        )
        assert sub_res.status_code == 200
        child_sid = sub_res.json()["snapshot_id"]

        # status should expose latest_snapshot_id while keeping snapshot_id backwards-compatible
        status_job = client.get("/api/culling/status").json()["jobs"][0]
        assert status_job["snapshot_id"] == sid
        assert status_job["latest_snapshot_id"] == child_sid

        archive_items = app.state.culling.build_archive_items(child_sid)
        assert len(archive_items) == 1
        assert archive_items[0]["precomputed_boxes"] == [[100.0, 20.0, 190.0, 140.0]]

        # Concurrency guard: busy culling or busy task_manager -> 409
        app.state.culling.current["running"] = True
        try:
            assert client.post(f"/api/culling/snapshots/{child_sid}/archive", json={}).status_code == 409
        finally:
            app.state.culling.current["running"] = False

        app.state.runtime.task_manager.is_running = True
        try:
            assert client.post(f"/api/culling/snapshots/{child_sid}/archive", json={}).status_code == 409
        finally:
            app.state.runtime.task_manager.is_running = False


def test_regular_pipeline_skips_culling_rejected_photos(tmp_path):
    app, _root, _out, db_path = _make_app(tmp_path)
    with TestClient(app) as client:
        sid = _run_culling_analysis(app, client)
        snap = client.get(f"/api/culling/snapshots/{sid}").json()
        by_name = {item["filename"]: snap["version_map"][key] for key, item in snap["report"]["items"].items()}

        client.post(f"/api/culling/snapshots/{sid}/decisions/{by_name['reject_bird.jpg']}", json={"decision": "reject"})
        client.post(f"/api/culling/snapshots/{sid}/decisions/{by_name['keep_bird.jpg']}", json={"decision": "keep"})

    config = dict(app.state.runtime.config)
    config["processing"] = {**config["processing"], "quality_mode": "disabled"}
    detect_mock = Mock(return_value=[([10.0, 10.0, 120.0, 120.0], 0.92)])
    pipeline = _build_lightweight_pipeline(db_path, config, detect_mock=detect_mock)
    pipeline.run()
    pipeline.db.close()

    # Only keep_bird & undecided_bird should run YOLO (2 calls, not 3)
    assert detect_mock.call_count == 2

    catalogue = AssetCatalogue(db_path)
    obs = catalogue._read("SELECT outcome, reason, version_id FROM asset_observations", ())
    rejected_obs = [r for r in obs if r["version_id"] == by_name["reject_bird.jpg"] and r["outcome"] == "skipped"]
    assert rejected_obs and rejected_obs[0]["reason"] == "culling_rejected"

    mgr = IOCManager(str(db_path))
    archived_paths = [r["original_path"] for r in mgr.conn.execute("SELECT original_path FROM photos").fetchall()]
    mgr.close()
    assert len(archived_paths) == 2
    assert all("reject_bird" not in p for p in archived_paths)


def test_crop_and_resize_exif_transpose_handles_rotated_portrait(tmp_path):
    # Raw image is 120x60 with top-right marker; EXIF Orientation=6 rotates 270 deg -> oriented 60x120
    raw = Image.new("RGB", (120, 60), (20, 20, 20))
    for x in range(60, 120):
        for y in range(0, 60):
            raw.putpixel((x, y), (240, 200, 40))  # bright yellow in raw right half -> bottom in oriented 60x120
    exif = Image.Exif()
    exif[0x0112] = 6  # Rotate 90 CW for display (270 in PIL ImageOps transpose)
    src = tmp_path / "rotated.jpg"
    raw.save(src, exif=exif, quality=95)

    out = tmp_path / "crop.jpg"
    # In oriented 60x120 image, bright yellow occupies [0, 60, 60, 120]
    ok = ImageProcessor.crop_and_resize(str(src), [5, 65, 55, 115], str(out), target_size=64, padding=0, exif_transpose=True)
    assert ok is True
    with Image.open(out) as cropped:
        px = cropped.getpixel((cropped.width // 2, cropped.height // 2))
        assert px[0] > 180 and px[1] > 150 and px[2] < 100


def test_culling_page_renders_simplified_dark_studio_ui(tmp_path):
    app, _root, _out, _db_path = _make_app(tmp_path)
    with TestClient(app) as client:
        resp = client.get("/culling")
        assert resp.status_code == 200
        html = resp.text
        assert "cdn.bootcdn.net" not in html
        assert "/lib/js/culling.js" in html
        assert "archive-kept-btn" in html
        assert "compare-modal" in html
        assert "quarantine-drawer" in html
        assert 'id="revisions"' not in html
        assert 'id="default-mode"' not in html
