import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, List, Optional

from . import legacy_ioc_importer
from .photo_repository import PhotoRepository
from .taxonomy_repository import TaxonomyRepository
from src.storage.sqlite_conn import open_sqlite

class IOCManager:
    def __init__(
        self,
        db_path: str,
        base_dir: str = "",
        source_base_dir: str = "",
        processed_base_dir: str = ""
    ):
        self.db_path = db_path
        self._use_shared_connection_only = db_path == ":memory:"
        self._write_lock = threading.Lock()
        if base_dir and not source_base_dir:
            source_base_dir = base_dir
        self.source_base_dir = Path(source_base_dir) if source_base_dir else None
        self.processed_base_dir = Path(processed_base_dir) if processed_base_dir else None
        # Ensure parent directory exists
        db_file = Path(db_path)
        self._db_file = db_file
        db_file.parent.mkdir(parents=True, exist_ok=True)
        self.conn = self._create_connection()
        self.taxonomy_repo = TaxonomyRepository(self._operation_connection)
        self.photo_repo = PhotoRepository(
            self._operation_connection,
            to_storage_original_path=self.to_storage_original_path,
            to_storage_processed_path=self.to_storage_processed_path,
            update_species_stats_conn=TaxonomyRepository.update_species_stats_for_photo_conn,
        )
        # Removed persistent self.cursor for thread safety
        self._init_db()

    def _create_connection(self):
        return open_sqlite(
            str(self._db_file),
            mode="rwc",
            wal=not self._use_shared_connection_only,
            check_same_thread=False,
        )

    @contextmanager
    def _operation_connection(self, write: bool = False):
        if self._use_shared_connection_only:
            yield self.conn
            return

        if write:
            with self._write_lock:
                conn = self._create_connection()
                try:
                    yield conn
                    conn.commit()
                finally:
                    conn.close()
            return

        conn = self._create_connection()
        try:
            yield conn
        finally:
            conn.close()

    def _abs_to_rel(self, abs_path: str, base_dir: Optional[Path]) -> str:
        """Convert absolute path to relative path based on base_dir."""
        if not base_dir or not abs_path:
            return abs_path
        try:
            return Path(abs_path).relative_to(base_dir).as_posix()
        except ValueError:
            return abs_path  # Not under base_dir, keep as is

    def _rel_to_abs(self, rel_path: str, base_dir: Optional[Path]) -> str:
        """Convert relative path to absolute path based on base_dir."""
        if not base_dir or not rel_path:
            return rel_path
        p = Path(rel_path)
        if p.is_absolute():
            return rel_path
        return str(base_dir / p)

    def to_storage_original_path(self, abs_path: str) -> str:
        return self._abs_to_rel(abs_path, self.source_base_dir)

    def to_storage_processed_path(self, abs_path: str) -> str:
        return self._abs_to_rel(abs_path, self.processed_base_dir)

    def resolve_original_path(self, stored_path: str) -> str:
        return self._rel_to_abs(stored_path, self.source_base_dir)

    def resolve_processed_path(self, stored_path: str) -> str:
        return self._rel_to_abs(stored_path, self.processed_base_dir)

    def _init_db(self):
        # Taxonomy Table
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS taxonomy (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scientific_name TEXT UNIQUE,
                chinese_name TEXT,
                family_cn TEXT,
                order_cn TEXT,
                genus_cn TEXT,
                genus_sci TEXT,
                family_sci TEXT,
                order_sci TEXT,
                english_name TEXT
            )
        ''')
        # Create index for faster search (basic indexes that should always exist)
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_sci_name ON taxonomy(scientific_name)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_cn_name ON taxonomy(chinese_name)')

        # Photos Table
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS photos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path TEXT,
                filename TEXT,
                original_path TEXT,
                file_hash TEXT,
                captured_date TEXT,
                location_tag TEXT,
                primary_bird_cn TEXT,
                scientific_name TEXT,
                confidence_score REAL,
                label_source TEXT NOT NULL DEFAULT 'automatic',
                manual_verified_at TEXT,
                quality_score REAL,
                quality_details_json TEXT,
                width INTEGER,
                height INTEGER
            )
        ''')

        # Label provenance for legacy and newly analyzed photos.
        photo_columns = {row[1] for row in self.conn.execute("PRAGMA table_info(photos)")}
        if "taxonomy_version" not in photo_columns:
            self.conn.execute("ALTER TABLE photos ADD COLUMN taxonomy_version TEXT NOT NULL DEFAULT 'legacy-unversioned'")

        # Scan History Table
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS scan_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                start_time TEXT,
                end_time TEXT,
                range_start TEXT,
                range_end TEXT,
                processed_count INTEGER,
                duration_seconds REAL,
                status TEXT
            )
        ''')

        # Migration - Photos table
        try:
            self.conn.execute("SELECT file_hash, original_path, candidates_json FROM photos LIMIT 1")
        except sqlite3.OperationalError:
            logging.info("Migrating database: Adding new columns to photos...")
            try: self.conn.execute("ALTER TABLE photos ADD COLUMN file_hash TEXT")
            except: pass
            try: self.conn.execute("ALTER TABLE photos ADD COLUMN original_path TEXT")
            except: pass
            try: self.conn.execute("ALTER TABLE photos ADD COLUMN candidates_json TEXT")
            except: pass

        # Migration - Add web path columns
        try:
            self.conn.execute("SELECT web_processed_path, web_raw_path FROM photos LIMIT 1")
        except sqlite3.OperationalError:
            logging.info("Migrating database: Adding web path columns to photos...")
            try: self.conn.execute("ALTER TABLE photos ADD COLUMN web_processed_path TEXT")
            except: pass
            try: self.conn.execute("ALTER TABLE photos ADD COLUMN web_raw_path TEXT")
            except: pass

        # Human-confirmed labels are the only safe source for future visual prototypes.
        try:
            self.conn.execute("SELECT label_source, manual_verified_at FROM photos LIMIT 1")
        except sqlite3.OperationalError:
            logging.info("Migrating database: Adding photo label provenance columns...")
            try:
                self.conn.execute(
                    "ALTER TABLE photos ADD COLUMN label_source TEXT NOT NULL DEFAULT 'automatic'"
                )
            except sqlite3.OperationalError:
                pass
            try:
                self.conn.execute("ALTER TABLE photos ADD COLUMN manual_verified_at TEXT")
            except sqlite3.OperationalError:
                pass
        self.conn.execute(
            "UPDATE photos SET label_source = 'automatic' "
            "WHERE label_source IS NULL OR label_source = ''"
        )

        try:
            self.conn.execute("SELECT quality_score, quality_details_json FROM photos LIMIT 1")
        except sqlite3.OperationalError:
            logging.info("Migrating database: Adding photo quality columns...")
            try:
                self.conn.execute("ALTER TABLE photos ADD COLUMN quality_score REAL")
            except sqlite3.OperationalError:
                pass
            try:
                self.conn.execute("ALTER TABLE photos ADD COLUMN quality_details_json TEXT")
            except sqlite3.OperationalError:
                pass

        # Migration - Taxonomy table (add genus, family_sci, order_sci, english_name)
        try:
            self.conn.execute("SELECT genus_cn, genus_sci, family_sci, order_sci, english_name FROM taxonomy LIMIT 1")
        except sqlite3.OperationalError:
            logging.info("Migrating database: Adding new columns to taxonomy...")
            try: self.conn.execute("ALTER TABLE taxonomy ADD COLUMN genus_cn TEXT")
            except: pass
            try: self.conn.execute("ALTER TABLE taxonomy ADD COLUMN genus_sci TEXT")
            except: pass
            try: self.conn.execute("ALTER TABLE taxonomy ADD COLUMN family_sci TEXT")
            except: pass
            try: self.conn.execute("ALTER TABLE taxonomy ADD COLUMN order_sci TEXT")
            except: pass
            try: self.conn.execute("ALTER TABLE taxonomy ADD COLUMN english_name TEXT")
            except: pass

            # After adding columns, create additional indexes
            try: self.conn.execute("CREATE INDEX IF NOT EXISTS idx_order ON taxonomy(order_cn, order_sci)")
            except: pass
            try: self.conn.execute("CREATE INDEX IF NOT EXISTS idx_family ON taxonomy(family_cn, family_sci)")
            except: pass
            try: self.conn.execute("CREATE INDEX IF NOT EXISTS idx_genus ON taxonomy(genus_cn, genus_sci)")
            except: pass

            self.conn.commit()

        # Create indexes for photos table (for taxonomy tree queries)
        try: self.conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_sci_name ON photos(scientific_name)")
        except: pass
        try: self.conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_date ON photos(captured_date)")
        except: pass
        try:
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_photos_label_source "
                "ON photos(label_source, scientific_name)"
            )
        except sqlite3.OperationalError:
            pass

        # Species Stats Table (for fast taxonomy tree queries)
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS species_stats (
                scientific_name TEXT PRIMARY KEY,
                photo_count INTEGER DEFAULT 0,
                order_cn TEXT,
                order_sci TEXT,
                family_cn TEXT,
                family_sci TEXT,
                genus_cn TEXT,
                genus_sci TEXT,
                chinese_name TEXT,
                english_name TEXT,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        try: self.conn.execute("CREATE INDEX IF NOT EXISTS idx_species_stats_count ON species_stats(photo_count DESC)")
        except: pass
        self.conn.commit()

    def load_genus_mapping(self, cn_excel_path: str) -> Dict[str, str]:
        return legacy_ioc_importer.load_genus_mapping(cn_excel_path)

    def load_csv_mapping(self, csv_path: str, sci_col: str, cn_col: str) -> Dict[str, str]:
        return legacy_ioc_importer.load_csv_mapping(csv_path, sci_col, cn_col)

    def _read_excel_as_dataframe(self, excel_path: str):
        return legacy_ioc_importer.read_excel_as_dataframe(excel_path)

    def import_from_excel(
        self,
        excel_path: str,
        genus_mapping: Dict[str, str] = None,
        order_mapping: Dict[str, str] = None,
        family_mapping: Dict[str, str] = None,
        refs_dir: str = None,
    ):
        legacy_ioc_importer.import_from_excel(
            self.conn,
            excel_path,
            genus_mapping=genus_mapping,
            order_mapping=order_mapping,
            family_mapping=family_mapping,
            refs_dir=refs_dir,
            read_excel_fn=self._read_excel_as_dataframe,
        )

    def get_bird_info(self, scientific_name: str) -> Optional[Dict]:
        return self.taxonomy_repo.get_bird_info(scientific_name)

    def search_species(self, query: str, limit: int = 20) -> List[Dict]:
        return self.taxonomy_repo.search_species(query, limit=limit)

    def get_taxonomy_tree(self, include_empty: bool = True, date_filter: str = None) -> List[Dict]:
        return self.taxonomy_repo.get_taxonomy_tree(include_empty=include_empty, date_filter=date_filter)

    def get_stats_by_level(self, level: str, date_filter: str = None) -> List[Dict]:
        return self.taxonomy_repo.get_stats_by_level(level, date_filter=date_filter)

    def search_taxonomy(self, query: str, limit: int = 20) -> List[Dict]:
        return self.taxonomy_repo.search_taxonomy(query, limit=limit)

    def check_hash_exists(self, file_hash: str) -> bool:
        return self.photo_repo.check_hash_exists(file_hash)

    def get_all_hashes(self) -> set:
        return self.photo_repo.get_all_hashes()

    def add_photo_record(self, record: Dict):
        return self.photo_repo.add_photo_record(record)

    def upsert_no_detection_photo(self, record: Dict):
        return self.photo_repo.upsert_no_detection_photo(record)

    def delete_no_detection_placeholder(self, original_path: str) -> int:
        return self.photo_repo.delete_no_detection_placeholder(original_path)

    def prepare_photo_record(self, conn, record: Dict) -> Dict:
        return self.photo_repo.prepare_photo_record(conn, record)

    def insert_photo_record_conn(self, conn, record: Dict):
        return self.photo_repo.insert_photo_record_conn(conn, record)

    def update_photo_species(self, photo_id: int, scientific_name: str, chinese_name: str):
        self.photo_repo.update_photo_species(photo_id, scientific_name, chinese_name)

    def add_scan_history(self, record: Dict):
        self.photo_repo.add_scan_history(record)

    def get_recent_scans(self, limit: int = 5) -> List[Dict]:
        return self.photo_repo.get_recent_scans(limit=limit)

    def rebuild_species_stats(self):
        self.taxonomy_repo.rebuild_species_stats()

    def update_species_stats_for_photo(self, scientific_name: str):
        self.taxonomy_repo.update_species_stats_for_photo(scientific_name)

    def _update_species_stats_for_photo_conn(self, conn, scientific_name: str):
        self.taxonomy_repo.update_species_stats_for_photo_conn(conn, scientific_name)

    def get_species_stats_fast(self, min_count: int = 1) -> List[Dict]:
        return self.taxonomy_repo.get_species_stats_fast(min_count=min_count)

    def get_taxonomy_tree_fast(self, include_empty: bool = False) -> List[Dict]:
        return self.taxonomy_repo.get_taxonomy_tree_fast(include_empty=include_empty)

    def close(self):
        self.conn.close()
