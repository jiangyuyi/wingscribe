"""Persistence operations for archived photo records and scan history."""
from typing import Dict, List

from .taxonomy_catalogue import current_release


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
        if record.get("scientific_name"):
            self._update_species_stats_conn(conn, record["scientific_name"])
        return cursor.lastrowid

    def add_photo_record(self, record: Dict):
        with self._operation_connection(write=True) as conn:
            return self.insert_photo_record_conn(conn, self.prepare_photo_record(conn, record))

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

            if old_sci_name:
                self._update_species_stats_conn(conn, old_sci_name)
            if scientific_name:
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
