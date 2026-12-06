import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from PIL import Image

from src.core.io.local import LocalProvider
from src.metadata.ioc_manager import IOCManager
from src.pipeline_runner import WingScribePipeline
from src.storage.catalogue import AssetCatalogue
from src.web.app import create_app
from src.web.task_manager import TaskManager


def _setup_app_with_no_detection(tmp_path: Path):
    source_dir = tmp_path / "source"
    output_dir = tmp_path / "output"
    day_dir = source_dir / "20261130park"
    day_dir.mkdir(parents=True)
    output_dir.mkdir(parents=True)

    raw_miss = day_dir / "DSC0001.JPG"
    Image.new("RGB", (640, 480), (90, 110, 130)).save(raw_miss, quality=90)
    raw_bytes_before = raw_miss.read_bytes()

    db_path = tmp_path / "test.db"
    mgr = IOCManager(str(db_path), source_base_dir=str(source_dir), processed_base_dir=str(output_dir))
    mgr.conn.execute(
        """
        INSERT OR IGNORE INTO taxonomy
        (scientific_name, chinese_name, family_cn, order_cn, genus_cn, genus_sci, family_sci, order_sci, english_name)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ("Passer montanus", "麻雀", "雀科", "雀形目", "麻雀属", "Passer", "Passeridae", "Passeriformes", "Eurasian Tree Sparrow"),
    )
    mgr.conn.commit()
    mgr.upsert_no_detection_photo(
        {
            "file_path": "",
            "filename": "DSC0001.JPG",
            "original_path": str(raw_miss),
            "file_hash": "hash_miss_1",
            "captured_date": "20261130",
            "location_tag": "Park",
            "primary_bird_cn": "未检测到鸟类",
            "scientific_name": "NoDetection",
            "confidence_score": 0.0,
            "label_source": "no_detection",
            "manual_verified_at": None,
            "quality_score": 0.42,
            "quality_details_json": "{}",
            "width": 640,
            "height": 480,
            "candidates_json": json.dumps(
                [{"sci": "Passer montanus", "cn": "麻雀", "score": 0.38, "source": "center_crop_hint"}],
                ensure_ascii=False,
            ),
        }
    )
    # Rescanning the same image must refresh in place rather than duplicate rows.
    mgr.upsert_no_detection_photo(
        {
            "file_path": "",
            "filename": "DSC0001.JPG",
            "original_path": str(raw_miss),
            "file_hash": "hash_miss_1",
            "captured_date": "20261130",
            "location_tag": "Park",
            "primary_bird_cn": "未检测到鸟类",
            "scientific_name": "NoDetection",
            "confidence_score": 0.0,
            "label_source": "no_detection",
            "manual_verified_at": None,
            "quality_score": 0.55,
            "quality_details_json": "{}",
            "width": 640,
            "height": 480,
            "candidates_json": json.dumps(
                [{"sci": "Passer montanus", "cn": "麻雀", "score": 0.44, "source": "center_crop_hint"}],
                ensure_ascii=False,
            ),
        }
    )
    assert mgr.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 1
    mgr.close()

    app = create_app(
        tmp_path,
        config_override={
            "paths": {
                "sources": [{"path": str(source_dir), "enabled": True, "recursive": True}],
                "output": {
                    "root_dir": str(output_dir),
                    "structure_template": "{source_structure}/{filename}_{species_cn}_{confidence}",
                    "write_back_to_source": False,
                },
                "db_path": str(db_path),
            }
        },
    )
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(exist_ok=True)
    (cfg_dir / "settings.yaml").write_text("paths:\n  sources: []\n", encoding="utf-8")
    app.state.runtime.exif_writer.write_metadata = lambda *a, **kw: True
    return app, db_path, source_dir, output_dir, raw_miss, raw_bytes_before


def test_no_detection_excluded_from_species_and_archived_on_manual_label(tmp_path):
    app, db_path, _src, output_dir, raw_miss, raw_bytes_before = _setup_app_with_no_detection(tmp_path)
    with TestClient(app) as client:
        stats = client.get("/api/stats").json()
        assert stats["total_photos"] == 1
        assert stats["total_species"] == 0

        cards = client.get("/api/species/cards").json()
        assert cards["total_species"] == 0
        assert cards["species"] == []

        miss_page = client.get("/api/photos", params={"status": "no_detection"}).json()
        assert miss_page["total_count"] == 1
        photo = miss_page["photos"][0]
        assert photo["label_source"] == "no_detection"
        assert photo["web_processed_path"] is None
        assert photo["web_raw_path"]
        assert photo["candidates"][0]["source"] == "center_crop_hint"

        confirm_res = client.post("/api/photos/confirm", json={"photo_ids": [photo["id"]]}).json()
        assert confirm_res["confirmed_ids"] == []
        assert confirm_res["skipped_uncertain"] == [photo["id"]]

        update_res = client.post(
            "/api/update_label",
            json={"photo_id": photo["id"], "scientific_name": "Passer montanus", "chinese_name": "麻雀"},
        )
        assert update_res.status_code == 200

        stats_after = client.get("/api/stats").json()
        assert stats_after["total_species"] == 1
        assert client.get("/api/photos", params={"status": "no_detection"}).json()["total_count"] == 0
        verified = client.get("/api/photos", params={"status": "verified"}).json()
        assert verified["total_count"] == 1
        assert verified["photos"][0]["web_processed_path"] is not None

        archived_files = sorted({p for p in output_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".jpg"})
        assert len(archived_files) == 1
        with Image.open(archived_files[0]) as out_img:
            assert out_img.size == (640, 480)
        assert raw_miss.read_bytes() == raw_bytes_before


def test_task_manager_tracks_and_restores_outcome_summary(tmp_path):
    import threading

    source = tmp_path / "source"
    day = source / "20261130park"
    day.mkdir(parents=True)
    miss = day / "miss.jpg"
    hit = day / "hit.jpg"
    Image.new("RGB", (64, 64), "gray").save(miss)
    Image.new("RGB", (64, 64), "blue").save(hit)

    db_path = tmp_path / "catalogue.db"
    pipeline = WingScribePipeline.__new__(WingScribePipeline)
    pipeline._recognizer_inference_lock = threading.Lock()
    pipeline._recognizer_init_error = None
    pipeline.batch_lock = threading.Lock()
    pipeline.catalogue = AssetCatalogue(db_path)
    pipeline.catalogue.initialize()
    pipeline.db = IOCManager(str(db_path), source_base_dir=str(source), processed_base_dir=str(tmp_path / "out"))
    pipeline.taxonomy_version = "test-v1"
    pipeline.all_labels = ["Passer montanus"]
    pipeline.output_root = str(tmp_path / "out")
    pipeline.source_dir = str(source)
    pipeline.existing_hashes = set()
    pipeline.total_files = pipeline.processed_count = 0
    pipeline._progress_callback = None
    pipeline._summary_callback = None
    pipeline._summary_lock = threading.Lock()
    pipeline.run_summary = pipeline._empty_run_summary()
    pipeline.config = {
        "paths": {"sources": [{"path": str(source), "enabled": True}], "output": {"root_dir": str(tmp_path / "out")}},
        "processing": {"target_size": 32, "crop_padding": 0, "quality_mode": "disabled", "no_detection_policy": "record_only"},
        "recognition": {"top_k": 1},
    }
    pipeline.recognizer = SimpleNamespace(predict_batch=lambda paths, labels, top_k=1: [
        [{"scientific_name": "Passer montanus", "confidence": 0.9}] for _ in paths
    ])
    pipeline._detector = SimpleNamespace(detect=lambda path: [] if path.endswith("miss.jpg") else [([0, 0, 32, 32], 0.9)])
    pipeline._archive_item = lambda item, *args: item["catalogue_detection"].update(output_path=None)

    from src.storage.pipeline_jobs import pipeline_job
    provider = LocalProvider(str(source))
    with pipeline_job(pipeline, {"mode": "folders", "paths": [str(source)]}):
        for f in (miss, hit):
            pipeline.process_image(provider, SimpleNamespace(path=str(f), name=f.name, size=f.stat().st_size), {})
        # Second pass triggers skipped summary count cleanly.
        pipeline.process_image(provider, SimpleNamespace(path=str(miss), name=miss.name, size=miss.stat().st_size), {})

    assert pipeline.run_summary == {
        "succeeded": 1,
        "no_detection": 1,
        "quality_filtered": 0,
        "skipped": 1,
        "failed": 0,
    }
    pipeline.db.close()

    # Verify TaskManager restores summary after process restart.
    tm = TaskManager(
        config_path=str(tmp_path / "config/settings.yaml"),
        config_override={"paths": {"db_path": str(db_path)}},
    )
    snap = tm.snapshot()
    assert snap["summary"] == {
        "succeeded": 1,
        "no_detection": 1,
        "quality_filtered": 0,
        "skipped": 1,
        "failed": 0,
    }
