from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from src.storage.catalogue import AssetCatalogue
from src.storage.culling import CullingStore
from src.storage.quarantine import QuarantineJournal
from src.web import path_helpers
from src.web.app import create_app


def _make_app(tmp_path):
    source = tmp_path / "source"
    processed = tmp_path / "processed"
    source.mkdir()
    processed.mkdir()
    secret = tmp_path / "config" / "secrets.yaml"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("recognition:\n  dongniao:\n    key: secret\n", encoding="utf-8")

    app = create_app(
        tmp_path,
        config_override={
            "paths": {
                "sources": [{"path": str(source), "enabled": True, "recursive": True}],
                "output": {"root_dir": str(processed)},
                "db_path": str(tmp_path / "db" / "wingscribe.db"),
            }
        },
    )
    return app, source, processed, secret


def test_raw_and_processed_reject_path_traversal_and_drive_escape(tmp_path):
    app, source, processed, secret = _make_app(tmp_path)
    (source / "bird.jpg").write_bytes(b"raw")
    (processed / "crop.jpg").write_bytes(b"crop")

    with TestClient(app) as client:
        assert client.get("/raw/source-0/bird.jpg").status_code == 200
        assert client.get("/processed/crop.jpg").status_code == 200

        assert client.get("/raw/source-0/../config/secrets.yaml").status_code == 404
        assert client.get(f"/raw/source-0/{secret.as_posix()}").status_code == 404
        assert client.get("/processed/../config/secrets.yaml").status_code == 404
        assert client.get(f"/processed/{secret.as_posix()}").status_code == 404


def test_resolve_processed_web_path_rejects_sibling_prefix(tmp_path, caplog):
    processed = tmp_path / "out"
    sibling = tmp_path / "out_backup"
    processed.mkdir()
    sibling.mkdir()
    target = sibling / "bird.jpg"
    target.write_bytes(b"x")

    import logging
    logger = logging.getLogger("test")
    assert path_helpers.resolve_processed_web_path(str(target), processed, tmp_path, logger) is None
    assert path_helpers.resolve_processed_web_path(str(processed / "sub/bird.jpg"), processed, tmp_path, logger) == "/processed/sub/bird.jpg"


def test_folder_children_and_start_by_folders_enforce_source_boundaries(tmp_path):
    app, source, _, _ = _make_app(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    inside = source / "trip"
    inside.mkdir()

    with TestClient(app) as client:
        assert client.get(f"/api/pipeline/folders/{outside.as_posix()}").status_code == 403
        assert client.get(f"/api/pipeline/folders/{inside.as_posix()}").status_code == 200

        resp = client.post("/api/pipeline/start_by_folders", json={"paths": [str(outside)], "recursive": True})
        assert resp.status_code == 200
        assert resp.json()["status"] == "error"


def test_pipeline_start_blocked_while_culling_running(tmp_path):
    app, source, _, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        app.state.culling.current["running"] = True
        try:
            resp = client.post("/api/pipeline/start", json={})
            assert resp.json()["status"] == "error"
            resp2 = client.post("/api/pipeline/start_by_folders", json={"paths": [str(source)], "recursive": True})
            assert resp2.json()["status"] == "error"
        finally:
            app.state.culling.current["running"] = False


def test_cross_origin_writes_rejected_across_app(tmp_path):
    app, _, _, _ = _make_app(tmp_path)
    headers = {"Origin": "https://evil.example"}
    with TestClient(app) as client:
        assert client.post("/api/update_label", json={"photo_id": 1, "scientific_name": "X", "chinese_name": "Y"}, headers=headers).status_code == 403
        assert client.post("/api/admin/reset", headers=headers).status_code == 403
        assert client.post("/api/config/save", json={"configs": []}, headers=headers).status_code == 403


def test_reset_system_refuses_when_unresolved_quarantine_or_running_task(tmp_path):
    app, source, _, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        app.state.culling.current["running"] = True
        try:
            resp = client.post("/api/admin/reset")
            assert resp.json()["status"] == "error"
        finally:
            app.state.culling.current["running"] = False

        db_path = app.state.runtime.db_path
        cat = AssetCatalogue(db_path)
        cat.initialize(backup_dir=db_path.parent / "backups")
        store = CullingStore(db_path)
        store.initialize(backup_dir=db_path.parent / "backups")
        journal = QuarantineJournal(store)
        journal.initialize()
        with cat.transaction() as tx:
            sid = tx.register_source(str(source))
            reg = tx.register_asset(sid, "bird.jpg", size_bytes=10, mtime_ns=1, fingerprint="sha256:" + "a" * 64)
        journal.save({"operation_id": "a" * 32, "items": [{"version_id": reg["version_id"]}]})

        resp = client.post("/api/admin/reset")
        assert resp.json()["status"] == "error"
        assert "隔离" in resp.json()["detail"]


def test_culling_media_uses_disk_cache_and_detects_modified_source(tmp_path):
    app, source, _, _ = _make_app(tmp_path)
    img_path = source / "bird.jpg"
    Image.new("RGB", (80, 80), "gray").save(img_path)
    app.state.culling.detector_factory = lambda: (lambda frame: [(10, 10, 70, 70)], {"test": "cache-v1"})

    with TestClient(app) as client:
        assert client.post("/api/culling/start", json={"source": 0}).status_code == 202
        app.state.culling.thread.join(timeout=15)
        sid = client.get("/api/culling/status").json()["jobs"][0]["snapshot_id"]
        vid = next(iter(client.get(f"/api/culling/snapshots/{sid}").json()["version_map"].values()))

        first = client.get(f"/api/culling/snapshots/{sid}/media/{vid}")
        assert first.status_code == 200
        cache_files = list((app.state.runtime.db_path.parent / "cache" / "culling").glob(f"{vid}_thumb.jpg"))
        assert len(cache_files) == 1

        # Second request hits disk cache even if source pixels are read only via stat
        second = client.get(f"/api/culling/snapshots/{sid}/media/{vid}")
        assert second.status_code == 200
        assert second.content == first.content

        # Modifying the source file invalidates cache and returns 409
        Image.new("RGB", (90, 90), "white").save(img_path)
        third = client.get(f"/api/culling/snapshots/{sid}/media/{vid}")
        assert third.status_code == 409
