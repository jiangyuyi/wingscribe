"""Gallery query, species life-list cards, batch confirm, and EXIF inspection services."""
import json
from pathlib import Path
from typing import Optional, Sequence

from fastapi import HTTPException
from PIL import ExifTags, Image

from src.core.io.path_utils import is_within_directory
from src.metadata.taxonomy_catalogue import current_release
from src.web import path_helpers


SORT_OPTIONS = {
    "date_desc": "p.captured_date DESC, p.id DESC",
    "date_asc": "p.captured_date ASC, p.id ASC",
    "confidence_asc": "COALESCE(p.confidence_score, 0) ASC, p.id DESC",
    "confidence_desc": "COALESCE(p.confidence_score, 0) DESC, p.id DESC",
    "quality_desc": "COALESCE(p.quality_score, -1) DESC, p.id DESC",
}


def _parse_candidates(raw_json: Optional[str]) -> list[dict]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _hydrate_photo_dict(row, resolve_web_path, resolve_processed_web_path) -> dict:
    item = dict(row)
    item["web_raw_path"] = resolve_web_path(item.get("original_path"))
    item["web_processed_path"] = resolve_processed_web_path(item.get("file_path"))
    item["candidates"] = _parse_candidates(item.get("candidates_json"))
    return item


def _to_float(value) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, tuple) and len(value) == 2:
        num, den = value
        try:
            den_f = float(den)
            return float(num) / den_f if den_f != 0 else None
        except (TypeError, ValueError, ZeroDivisionError):
            return None
    try:
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _clean_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return str(value).replace("\x00", "").strip()


def _format_shutter(val) -> str:
    sec = _to_float(val)
    if sec is None or sec <= 0:
        return ""
    if sec < 0.5:
        denom = round(1.0 / sec)
        if denom >= 2:
            return f"1/{denom} s"
    return f"{sec:.2f}".rstrip("0").rstrip(".") + " s"


def _format_aperture(val) -> str:
    fnum = _to_float(val)
    if fnum is None or fnum <= 0:
        return ""
    text = f"{fnum:.1f}".rstrip("0").rstrip(".")
    return f"f/{text}"


def _format_focal_length(val) -> str:
    mm = _to_float(val)
    if mm is None or mm <= 0:
        return ""
    text = f"{mm:.1f}".rstrip("0").rstrip(".")
    return f"{text} mm"


def _format_bias(val) -> str:
    bias = _to_float(val)
    if bias is None:
        return ""
    if abs(bias) < 0.05:
        return "0 EV"
    sign = "+" if bias > 0 else ""
    return f"{sign}{bias:.1f}".rstrip("0").rstrip(".") + " EV"


def _resolve_readable_photo_path(
    original_path: Optional[str],
    processed_path: Optional[str],
    source_dirs: Sequence[Path],
    processed_dir: Optional[Path],
) -> tuple[Optional[Path], str]:
    if original_path:
        norm = original_path.replace("\\", "/")
        candidates = (
            [Path(norm)]
            if path_helpers.is_absolute_path(norm)
            else [Path(root) / norm for root in source_dirs]
        )
        for cand in candidates:
            for root in source_dirs:
                if is_within_directory(cand, root) and cand.is_file():
                    return cand, "original"

    if processed_path and processed_dir:
        norm = processed_path.replace("\\", "/")
        cand = Path(norm) if path_helpers.is_absolute_path(norm) else Path(processed_dir) / norm
        if is_within_directory(cand, processed_dir) and cand.is_file():
            return cand, "processed"

    return None, "none"


def list_photos(
    get_db_conn,
    resolve_web_path,
    resolve_processed_web_path,
    *,
    q: str = "",
    status: str = "",
    date: str = "",
    location: str = "",
    order_sci: str = "",
    family_sci: str = "",
    genus_sci: str = "",
    scientific_name: str = "",
    sort: str = "date_desc",
    limit: int = 50,
    offset: int = 0,
) -> dict:
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    order_sql = SORT_OPTIONS.get(sort, SORT_OPTIONS["date_desc"])

    conn = get_db_conn()
    cursor = conn.cursor()
    try:
        needs_taxonomy_join = bool(order_sci or family_sci or genus_sci)
        join_sql = (
            "LEFT JOIN taxonomy t ON LOWER(t.scientific_name) = LOWER(p.scientific_name)"
            if needs_taxonomy_join
            else ""
        )

        where_parts = []
        params = []

        clean_q = (q or "").strip()
        if clean_q:
            like = f"%{clean_q}%"
            where_parts.append(
                "(p.primary_bird_cn LIKE ? OR p.scientific_name LIKE ? OR p.location_tag LIKE ? "
                "OR p.captured_date LIKE ? OR p.filename LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        if status == "no_detection":
            where_parts.append(
                "(p.label_source = 'no_detection' OR p.scientific_name = 'NoDetection' "
                "OR p.primary_bird_cn = '未检测到鸟类')"
            )
        elif status == "uncertain":
            where_parts.append("(p.primary_bird_cn = ? OR p.scientific_name = ?)")
            params.extend(["待确认鸟种", "Uncertain"])
        elif status == "unverified":
            where_parts.append("(COALESCE(p.label_source, 'automatic') != 'manual')")
        elif status == "verified":
            where_parts.append("(p.label_source = 'manual')")

        if date:
            where_parts.append("p.captured_date = ?")
            params.append(date)

        if location:
            where_parts.append("p.location_tag = ?")
            params.append(location)

        if order_sci:
            where_parts.append("t.order_sci = ?")
            params.append(order_sci)
        if family_sci:
            where_parts.append("t.family_sci = ?")
            params.append(family_sci)
        if genus_sci:
            where_parts.append("t.genus_sci = ?")
            params.append(genus_sci)
        if scientific_name:
            where_parts.append("LOWER(p.scientific_name) = LOWER(?)")
            params.append(scientific_name)

        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

        count_sql = f"SELECT COUNT(DISTINCT p.id) FROM photos p {join_sql} {where_sql}"
        cursor.execute(count_sql, params)
        total_count = int(cursor.fetchone()[0])

        query_sql = (
            f"SELECT DISTINCT p.* FROM photos p {join_sql} {where_sql} "
            f"ORDER BY {order_sql} LIMIT ? OFFSET ?"
        )
        cursor.execute(query_sql, params + [limit, offset])
        rows = cursor.fetchall()
        photos = [_hydrate_photo_dict(r, resolve_web_path, resolve_processed_web_path) for r in rows]

        cursor.execute(
            "SELECT DISTINCT captured_date FROM photos "
            "WHERE captured_date IS NOT NULL AND captured_date != '' ORDER BY captured_date DESC"
        )
        dates = [r[0] for r in cursor.fetchall()]

        cursor.execute(
            "SELECT DISTINCT location_tag FROM photos "
            "WHERE location_tag IS NOT NULL AND location_tag != '' ORDER BY location_tag ASC"
        )
        locations = [r[0] for r in cursor.fetchall()]

        return {
            "photos": photos,
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "has_prev": offset > 0,
            "has_next": (offset + limit) < total_count,
            "facets": {
                "dates": dates,
                "locations": locations,
            },
        }
    finally:
        conn.close()


def get_photo_exif(
    get_db_conn,
    source_dirs: Sequence[Path],
    processed_dir: Optional[Path],
    photo_id: int,
) -> dict:
    conn = get_db_conn()
    try:
        row = conn.execute(
            "SELECT id, file_path, original_path FROM photos WHERE id = ?",
            (photo_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="照片不存在")

    target_path, source_kind = _resolve_readable_photo_path(
        row["original_path"],
        row["file_path"],
        source_dirs,
        processed_dir,
    )
    if target_path is None:
        return {
            "photo_id": photo_id,
            "available": False,
            "source": "none",
            "note": "原图与裁切图当前不可访问（来源目录可能未挂载）",
            "exif": {},
        }

    dimensions = ""
    file_size_mb = round(target_path.stat().st_size / (1024 * 1024), 2)
    exif_fields = {
        "camera": "",
        "lens": "",
        "focal_length": "",
        "focal_length_35mm": "",
        "aperture": "",
        "shutter_speed": "",
        "iso": "",
        "exposure_bias": "",
        "taken_at": "",
    }

    try:
        with Image.open(target_path) as img:
            width, height = img.size
            dimensions = f"{width} × {height}"
            exif = img.getexif()
            if exif:
                make = _clean_text(exif.get(0x010F))
                model = _clean_text(exif.get(0x0110))
                if make and model and model.lower().startswith(make.lower()):
                    exif_fields["camera"] = model
                else:
                    exif_fields["camera"] = " ".join(part for part in (make, model) if part)

                exif_ifd = {}
                try:
                    exif_ifd = exif.get_ifd(ExifTags.IFD.Exif) or {}
                except Exception:
                    exif_ifd = {}

                exif_fields["lens"] = _clean_text(exif_ifd.get(0xA434))
                exif_fields["focal_length"] = _format_focal_length(exif_ifd.get(0x920A))
                eq35 = _to_float(exif_ifd.get(0xA405))
                if eq35 and eq35 > 0:
                    exif_fields["focal_length_35mm"] = f"{int(round(eq35))} mm"
                exif_fields["aperture"] = _format_aperture(exif_ifd.get(0x829D))
                exif_fields["shutter_speed"] = _format_shutter(exif_ifd.get(0x829A))
                iso_val = exif_ifd.get(0x8827) or exif_ifd.get(0x8833)
                if isinstance(iso_val, (tuple, list)) and iso_val:
                    iso_val = iso_val[0]
                iso_num = _to_float(iso_val)
                if iso_num and iso_num > 0:
                    exif_fields["iso"] = f"ISO {int(round(iso_num))}"
                exif_fields["exposure_bias"] = _format_bias(exif_ifd.get(0x9204))
                exif_fields["taken_at"] = _clean_text(exif_ifd.get(0x9003) or exif.get(0x0132))
    except Exception:
        pass

    return {
        "photo_id": photo_id,
        "available": True,
        "source": source_kind,
        "dimensions": dimensions,
        "file_size_mb": file_size_mb,
        "exif": exif_fields,
    }


def confirm_photos(create_db_manager, photo_ids: list[int]) -> dict:
    unique_ids = list(dict.fromkeys(int(pid) for pid in photo_ids))
    if not unique_ids or len(unique_ids) > 500:
        raise HTTPException(status_code=400, detail="一次请确认 1 到 500 张照片")

    manager = create_db_manager()
    try:
        placeholders = ",".join("?" for _ in unique_ids)
        rows = manager.conn.execute(
            f"SELECT id, primary_bird_cn, scientific_name, label_source FROM photos WHERE id IN ({placeholders})",
            unique_ids,
        ).fetchall()
        by_id = {row["id"]: row for row in rows}

        confirmable_ids = []
        skipped_uncertain = []
        not_found = []

        for pid in unique_ids:
            row = by_id.get(pid)
            if row is None:
                not_found.append(pid)
            elif (
                row["primary_bird_cn"] in ("待确认鸟种", "未检测到鸟类")
                or row["scientific_name"] in ("Uncertain", "NoDetection")
                or row["label_source"] == "no_detection"
            ):
                skipped_uncertain.append(pid)
            else:
                confirmable_ids.append(pid)

        if confirmable_ids:
            with manager._write_lock:
                release = current_release(manager.conn)
                taxonomy_version = release["version"] if release else "legacy-unversioned"
                confirm_placeholders = ",".join("?" for _ in confirmable_ids)
                manager.conn.execute(
                    f"""
                    UPDATE photos
                    SET label_source = 'manual',
                        manual_verified_at = CURRENT_TIMESTAMP,
                        taxonomy_version = ?
                    WHERE id IN ({confirm_placeholders})
                    """,
                    [taxonomy_version] + confirmable_ids,
                )
                manager.conn.commit()

        return {
            "status": "success",
            "confirmed_count": len(confirmable_ids),
            "confirmed_ids": confirmable_ids,
            "skipped_uncertain": skipped_uncertain,
            "not_found": not_found,
        }
    finally:
        manager.close()


def list_species_cards(
    get_db_conn,
    resolve_web_path,
    resolve_processed_web_path,
    *,
    q: str = "",
    date: str = "",
    order_sci: str = "",
    family_sci: str = "",
    genus_sci: str = "",
    sort: str = "count_desc",
) -> dict:
    conn = get_db_conn()
    try:
        where_parts = [
            "p.scientific_name IS NOT NULL",
            "TRIM(p.scientific_name) != ''",
            "p.scientific_name NOT IN ('Uncertain', 'NoDetection')",
            "COALESCE(p.primary_bird_cn, '') NOT IN ('待确认鸟种', '未检测到鸟类')",
            "COALESCE(p.label_source, 'automatic') != 'no_detection'",
        ]
        params = []

        clean_q = (q or "").strip()
        if clean_q:
            like = f"%{clean_q}%"
            where_parts.append(
                "(p.primary_bird_cn LIKE ? OR p.scientific_name LIKE ? "
                "OR COALESCE(t.chinese_name, '') LIKE ? OR COALESCE(t.english_name, '') LIKE ? "
                "OR COALESCE(t.family_cn, '') LIKE ? OR COALESCE(t.order_cn, '') LIKE ?)"
            )
            params.extend([like, like, like, like, like, like])

        if date:
            where_parts.append("p.captured_date = ?")
            params.append(date)
        if order_sci:
            where_parts.append("t.order_sci = ?")
            params.append(order_sci)
        if family_sci:
            where_parts.append("t.family_sci = ?")
            params.append(family_sci)
        if genus_sci:
            where_parts.append("t.genus_sci = ?")
            params.append(genus_sci)

        sql = f"""
            SELECT p.id, p.file_path, p.original_path, p.captured_date, p.location_tag,
                   p.primary_bird_cn, p.scientific_name, p.label_source,
                   p.confidence_score, p.quality_score,
                   t.chinese_name AS tax_cn, t.english_name, t.order_cn, t.order_sci,
                   t.family_cn, t.family_sci, t.genus_cn
            FROM photos p
            LEFT JOIN taxonomy t ON LOWER(t.scientific_name) = LOWER(p.scientific_name)
            WHERE {' AND '.join(where_parts)}
            ORDER BY COALESCE(p.quality_score, -1) DESC,
                     COALESCE(p.confidence_score, 0) DESC,
                     p.captured_date DESC,
                     p.id DESC
        """
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    by_species = {}
    for row in rows:
        sci = row["scientific_name"]
        key = sci.lower()
        card = by_species.get(key)
        if card is None:
            card = {
                "scientific_name": sci,
                "chinese_name": row["tax_cn"] or row["primary_bird_cn"] or sci,
                "english_name": row["english_name"] or "",
                "order_cn": row["order_cn"] or "",
                "order_sci": row["order_sci"] or "",
                "family_cn": row["family_cn"] or "",
                "family_sci": row["family_sci"] or "",
                "genus_cn": row["genus_cn"] or "",
                "photo_count": 0,
                "verified_count": 0,
                "first_seen": None,
                "last_seen": None,
                "locations": [],
                "cover_photo_id": row["id"],
                "cover_processed_path": resolve_processed_web_path(row["file_path"]),
                "cover_raw_path": resolve_web_path(row["original_path"]),
            }
            by_species[key] = card

        card["photo_count"] += 1
        if row["label_source"] == "manual":
            card["verified_count"] += 1
        captured = row["captured_date"] or ""
        if captured:
            if not card["first_seen"] or captured < card["first_seen"]:
                card["first_seen"] = captured
            if not card["last_seen"] or captured > card["last_seen"]:
                card["last_seen"] = captured
        loc = (row["location_tag"] or "").strip()
        if loc and loc not in card["locations"] and len(card["locations"]) < 5:
            card["locations"].append(loc)

    cards = list(by_species.values())
    if sort == "latest_desc":
        cards.sort(key=lambda c: (c["last_seen"] or "", c["photo_count"]), reverse=True)
    elif sort == "first_asc":
        cards.sort(key=lambda c: (c["first_seen"] or "99999999", c["chinese_name"]))
    elif sort == "name_asc":
        cards.sort(key=lambda c: (c["chinese_name"], c["scientific_name"]))
    else:
        cards.sort(key=lambda c: (c["photo_count"], c["last_seen"] or ""), reverse=True)

    return {
        "species": cards,
        "total_species": len(cards),
        "total_photos": sum(c["photo_count"] for c in cards),
    }
