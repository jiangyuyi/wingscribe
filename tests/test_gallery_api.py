import json
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import ExifTags, Image

from src.metadata.ioc_manager import IOCManager
from src.web.app import create_app


def _seed_gallery_app(tmp_path: Path):
    source_dir = tmp_path / "source"
    output_dir = tmp_path / "output"
    day1 = source_dir / "20261129eastlake"
    day2 = source_dir / "20261130wetland"
    day1.mkdir(parents=True)
    day2.mkdir(parents=True)
    output_dir.mkdir(parents=True)

    # Create raw + processed files, including real Pillow EXIF on photo 1
    raw1 = day1 / "gull_01.jpg"
    exif = Image.Exif()
    exif[0x010F] = "Sony"
    exif[0x0110] = "Sony ILCE-1"
    exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
    exif_ifd[0xA434] = "FE 200-600mm F5.6-6.3 G OSS"
    exif_ifd[0x920A] = (500, 1)
    exif_ifd[0xA405] = 500
    exif_ifd[0x829D] = (56, 10)
    exif_ifd[0x829A] = (1, 1000)
    exif_ifd[0x8827] = 800
    exif_ifd[0x9204] = (3, 10)
    exif_ifd[0x9003] = "2026:11:29 08:30:12"
    Image.new("RGB", (320, 240), (100, 120, 150)).save(raw1, exif=exif, quality=90)

    raw2 = day2 / "gull_02.jpg"
    Image.new("RGB", (200, 150), (80, 90, 100)).save(raw2)

    proc1 = output_dir / "红嘴鸥" / "gull_01.jpg"
    proc2 = output_dir / "待确认鸟种" / "gull_02.jpg"
    proc3 = output_dir / "麻雀" / "sparrow_03.jpg"
    for p in (proc1, proc2, proc3):
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (128, 128), (120, 120, 120)).save(p)

    db_path = tmp_path / "gallery.db"
    mgr = IOCManager(str(db_path))
    mgr.conn.executemany(
        """
        INSERT OR IGNORE INTO taxonomy
        (scientific_name, chinese_name, family_cn, order_cn, genus_cn, genus_sci, family_sci, order_sci, english_name)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("Chroicocephalus ridibundus", "红嘴鸥", "鸥科", "鸻形目", "棕头鸥属", "Chroicocephalus", "Laridae", "Charadriiformes", "Black-headed Gull"),
            ("Passer montanus", "麻雀", "雀科", "雀形目", "麻雀属", "Passer", "Passeridae", "Passeriformes", "Eurasian Tree Sparrow"),
        ],
    )
    mgr.conn.executemany(
        """
        INSERT INTO photos
        (file_path, filename, original_path, file_hash, captured_date, location_tag,
         primary_bird_cn, scientific_name, confidence_score, label_source, quality_score,
         width, height, candidates_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                str(proc1), "gull_01.jpg", str(raw1), "h1", "20261129", "东湖",
                "红嘴鸥", "Chroicocephalus ridibundus", 0.94, "automatic", 0.85,
                320, 240, json.dumps([{"sci": "Chroicocephalus ridibundus", "cn": "红嘴鸥", "score": 0.94}], ensure_ascii=False),
            ),
            (
                str(proc2), "gull_02.jpg", str(raw2), "h2", "20261130", "沉湖湿地",
                "待确认鸟种", "Uncertain", 0.42, "automatic", 0.65,
                200, 150, json.dumps([{"sci": "Chroicocephalus ridibundus", "cn": "红嘴鸥", "score": 0.42}], ensure_ascii=False),
            ),
            (
                str(proc3), "sparrow_03.jpg", str(day1 / "missing_raw.jpg"), "h3", "20261130", "东湖",
                "麻雀", "Passer montanus", 0.99, "manual", 0.95,
                240, 240, json.dumps([{"sci": "Passer montanus", "cn": "麻雀", "score": 0.99}], ensure_ascii=False),
            ),
        ],
    )
    mgr.conn.commit()
    mgr.close()

    app = create_app(
        tmp_path,
        config_override={
            "paths": {
                "sources": [{"path": str(source_dir), "enabled": True, "recursive": True}],
                "output": {"root_dir": str(output_dir), "structure_pattern": "{species_cn}/{filename}"},
                "db_path": str(db_path),
            }
        },
    )
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(exist_ok=True)
    (cfg_dir / "settings.yaml").write_text("paths:\n  sources: []\n", encoding="utf-8")
    app.state.runtime.exif_writer.write_metadata = lambda *a, **kw: True
    return app, db_path, source_dir, output_dir


def test_api_photos_composable_filters_single_char_and_sorting(tmp_path):
    app, *_ = _seed_gallery_app(tmp_path)
    with TestClient(app) as client:
        # 1-char Chinese search "鸥"
        r1 = client.get("/api/photos", params={"q": "鸥"})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["total_count"] == 1
        assert d1["photos"][0]["primary_bird_cn"] == "红嘴鸥"
        assert set(d1["facets"]["locations"]) == {"东湖", "沉湖湿地"}
        assert set(d1["facets"]["dates"]) == {"20261130", "20261129"}

        # Compose status + location + sort=confidence_asc
        r2 = client.get("/api/photos", params={"status": "unverified", "sort": "confidence_asc"})
        assert r2.status_code == 200
        ids_ordered = [p["primary_bird_cn"] for p in r2.json()["photos"]]
        assert ids_ordered == ["待确认鸟种", "红嘴鸥"]

        # Taxonomy filter
        r3 = client.get("/api/photos", params={"family_sci": "Passeridae", "location": "东湖"})
        assert r3.status_code == 200
        assert [p["primary_bird_cn"] for p in r3.json()["photos"]] == ["麻雀"]

        # Pagination slice
        r4 = client.get("/api/photos", params={"limit": 1, "offset": 1, "sort": "date_desc"})
        assert r4.status_code == 200
        d4 = r4.json()
        assert d4["total_count"] == 3
        assert len(d4["photos"]) == 1
        assert d4["has_prev"] is True and d4["has_next"] is True


def test_api_photo_exif_reads_pillow_exif_and_handles_missing_files(tmp_path):
    app, db_path, _src, _out = _seed_gallery_app(tmp_path)
    with TestClient(app) as client:
        # Photo 1 has real EXIF on raw original
        r1 = client.get("/api/photos/1/exif")
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["available"] is True
        assert b1["source"] == "original"
        assert b1["dimensions"] == "320 × 240"
        assert "Sony ILCE-1" in b1["exif"]["camera"]
        assert b1["exif"]["lens"] == "FE 200-600mm F5.6-6.3 G OSS"
        assert b1["exif"]["focal_length"] == "500 mm"
        assert b1["exif"]["aperture"] == "f/5.6"
        assert b1["exif"]["shutter_speed"] == "1/1000 s"
        assert b1["exif"]["iso"] == "ISO 800"
        assert b1["exif"]["exposure_bias"] == "+0.3 EV"
        assert b1["exif"]["taken_at"] == "2026:11:29 08:30:12"

        # Photo 3 raw is missing -> falls back cleanly to processed crop
        r3 = client.get("/api/photos/3/exif")
        assert r3.status_code == 200
        b3 = r3.json()
        assert b3["available"] is True
        assert b3["source"] == "processed"

        # Missing photo ID -> 404
        assert client.get("/api/photos/9999/exif").status_code == 404

        # Unmounted/outside files -> available: False without 500
        mgr = IOCManager(str(db_path))
        mgr.conn.execute("UPDATE photos SET original_path = ?, file_path = ? WHERE id = 3", ("Z:/offline/a.jpg", "Z:/offline/b.jpg"))
        mgr.conn.commit()
        mgr.close()
        r3_offline = client.get("/api/photos/3/exif")
        assert r3_offline.status_code == 200
        assert r3_offline.json()["available"] is False


def test_confirm_and_batch_update_label_endpoints(tmp_path):
    app, db_path, *_ = _seed_gallery_app(tmp_path)
    with TestClient(app) as client:
        # Cross-origin blocked
        assert client.post("/api/photos/confirm", json={"photo_ids": [1]}, headers={"Origin": "https://evil.example"}).status_code == 403
        assert client.post("/api/photos/batch_update_label", json={"photo_ids": [1], "scientific_name": "Passer montanus", "chinese_name": "麻雀"}, headers={"Origin": "https://evil.example"}).status_code == 403

        # Confirm photo 1 (valid) and photo 2 (Uncertain -> skipped)
        conf_res = client.post("/api/photos/confirm", json={"photo_ids": [1, 2]})
        assert conf_res.status_code == 200
        body = conf_res.json()
        assert body["confirmed_ids"] == [1]
        assert body["skipped_uncertain"] == [2]

        mgr = IOCManager(str(db_path))
        row1 = mgr.conn.execute("SELECT label_source, manual_verified_at FROM photos WHERE id = 1").fetchone()
        mgr.close()
        assert row1["label_source"] == "manual"
        assert row1["manual_verified_at"] is not None

        # Batch update photos 2 & 3 + missing 9999
        batch_res = client.post(
            "/api/photos/batch_update_label",
            json={"photo_ids": [2, 9999], "scientific_name": "Chroicocephalus ridibundus", "chinese_name": "红嘴鸥"},
        )
        assert batch_res.status_code == 200
        b_json = batch_res.json()
        assert b_json["updated_ids"] == [2]
        assert len(b_json["failed"]) == 1 and b_json["failed"][0]["photo_id"] == 9999

        # After correcting photo 2 to 红嘴鸥, species cards should aggregate 2 红嘴鸥 and 1 麻雀
        cards = client.get("/api/species/cards").json()
        assert cards["total_species"] == 2
        by_sci = {c["scientific_name"]: c for c in cards["species"]}
        assert by_sci["Chroicocephalus ridibundus"]["photo_count"] == 2
        assert by_sci["Chroicocephalus ridibundus"]["verified_count"] == 2
        assert by_sci["Chroicocephalus ridibundus"]["first_seen"] == "20261129"
        assert by_sci["Chroicocephalus ridibundus"]["last_seen"] == "20261130"


def test_gallery_page_renders_offline_dark_studio_ui(tmp_path):
    app, *_ = _seed_gallery_app(tmp_path)
    with TestClient(app) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        html = resp.text
        assert "cdn.bootcdn.net" not in html
        assert "/lib/js/gallery.js" in html
        assert "lightbox-modal" in html
        assert "species-edit-modal" in html
        assert "view-mode-species" in html
        assert "batch-action-bar" in html
