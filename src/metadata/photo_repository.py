"""Persistence operations for archived photo records and scan history."""
from typing import Dict, List

from .taxonomy_catalogue import current_release

NON_SPECIES_SCI_NAMES = frozenset({"", "Uncertain", "NoDetection"})


class PhotoRepository:
    """Read/write repository for `photos` and `scan_history`."""

    def __init__(
        self,
        operation_connection,
        *,
        to_storage_original_path,
        to_storage_processed_path,
        update_species_stats_conn,
    ):
        self._operation_connection = operation_connection
        self._to_storage_original_path = to_storage_original_path
        self._to_storage_processed_path = to_storage_processed_path
        self._update_species_stats_conn = update_species_stats_conn

    def check_hash_exists(self, file_hash: str) -> bool:
        if not file_hash:
            return False
        with self._operation_connection() as conn:
            cursor = conn.execute("SELECT 1 FROM photos WHERE file_hash = ? LIMIT 1", (file_hash,))
            return cursor.fetchone() is not None

    def get_all_hashes(self) -> set:
        with self._operation_connection() as conn:
            cursor = conn.execute("SELECT file_hash FROM photos WHERE file_hash IS NOT NULL AND file_hash != ''")
            return {row[0] for row in cursor.fetchall()}

    def prepare_photo_record(self, conn, record: Dict) -> Dict:
        prepared = dict(record)
        if "file_path" in prepared and prepared["file_path"]:
            prepared["file_path"] = self._to_storage_processed_path(prepared["file_path"])
        if "original_path" in prepared and prepared["original_path"]:
            prepared["original_path"] = self._to_storage_original_path(prepared["original_path"])

        release = current_release(conn)
        prepared.setdefault("taxonomy_version", release["version"] if release else "legacy-unversioned")
        return prepared

    def insert_photo_record_conn(self, conn, record: Dict):
        """Insert a prepared record and statistics in the caller's transaction."""
        allowed = {row[1] for row in conn.execute("PRAGMA table_info(photos)")}
        if not record or not set(record).issubset(allowed - {"id"}):
            raise ValueError("Invalid photo record fields")
        keys = ", ".join(record.keys())
        placeholders = ", ".join(["?"] * len(record))
        cursor = conn.execute(f"INSERT INTO photos ({keys}) VALUES ({placeholders})", tuple(record.values()))
        sci_name = (record.get("scientific_name") or "").strip()
        if sci_name not in NON_SPECIES_SCI_NAMES and record.get("label_source") != "no_detection":
            self._update_species_stats_conn(conn, sci_name)
        return cursor.lastrowid

    def add_photo_record(self, record: Dict):
        with self._operation_connection(write=True) as conn:
            return self.insert_photo_record_conn(conn, self.prepare_photo_record(conn, record))

    def upsert_no_detection_photo(self, record: Dict):
        """Insert or refresh a `no_detection` gallery placeholder without creating duplicates."""
        with self._operation_connection(write=True) as conn:
            prepared = self.prepare_photo_record(conn, record)
            orig = prepared.get("original_path") or ""
            existing = conn.execute(
                "SELECT id, label_source FROM photos WHERE original_path = ? ORDER BY id DESC",
                (orig,),
            ).fetchall() if orig else []
            placeholder = next((r for r in existing if r["label_source"] == "no_detection"), None)
            if placeholder is not None:
                conn.execute(
                    """
                    UPDATE photos
                    SET file_hash = ?, captured_date = ?, location_tag = ?,
                        quality_score = ?, quality_details_json = ?,
                        width = ?, height = ?, candidates_json = ?,
                        taxonomy_version = ?
                    WHERE id = ?
                    """,
                    (
                        prepared.get("file_hash"),
                        prepared.get("captured_date"),
                        prepared.get("location_tag"),
                        prepared.get("quality_score"),
                        prepared.get("quality_details_json"),
                        prepared.get("width"),
                        prepared.get("height"),
                        prepared.get("candidates_json"),
                        prepared.get("taxonomy_version"),
                        placeholder["id"],
                    ),
                )
                return placeholder["id"]
            if existing:
                return existing[0]["id"]
            return self.insert_photo_record_conn(conn, prepared)

    def delete_no_detection_placeholder(self, original_path: str) -> int:
        if not original_path:
            return 0
        norm = self._to_storage_original_path(original_path)
        with self._operation_connection(write=True) as conn:
            cursor = conn.execute(
                "DELETE FROM photos WHERE original_path = ? AND label_source = 'no_detection'",
                (norm,),
            )
            return cursor.rowcount

    def update_photo_species(self, photo_id: int, scientific_name: str, chinese_name: str) -> None:
        with self._operation_connection(write=True) as conn:
            release = current_release(conn)
            taxonomy_version = release["version"] if release else "legacy-unversioned"
            row = conn.execute("SELECT scientific_name FROM photos WHERE id = ?", (photo_id,)).fetchone()
            old_sci_name = row[0] if row else None

            conn.execute(
                """
                UPDATE photos
                SET scientific_name = ?, primary_bird_cn = ?, confidence_score = 1.0,
                    label_source = 'manual', manual_verified_at = CURRENT_TIMESTAMP,
                    taxonomy_version = ?
                WHERE id = ?
                """,
                (scientific_name, chinese_name, taxonomy_version, photo_id),
            )

            if old_sci_name and old_sci_name.strip() not in NON_SPECIES_SCI_NAMES:
                self._update_species_stats_conn(conn, old_sci_name)
            if scientific_name and scientific_name.strip() not in NON_SPECIES_SCI_NAMES:
                self._update_species_stats_conn(conn, scientific_name)

    def add_scan_history(self, record: Dict) -> None:
        keys = ", ".join(record.keys())
        placeholders = ", ".join(["?"] * len(record))
        sql = f"INSERT INTO scan_history ({keys}) VALUES ({placeholders})"
        with self._operation_connection(write=True) as conn:
            conn.execute(sql, tuple(record.values()))

    def get_recent_scans(self, limit: int = 5) -> List[Dict]:
        with self._operation_connection() as conn:
            cursor = conn.execute("SELECT * FROM scan_history ORDER BY id DESC LIMIT ?", (limit,))
            return [dict(row) for row in cursor.fetchall()]
