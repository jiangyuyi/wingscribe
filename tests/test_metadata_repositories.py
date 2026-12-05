import subprocess
import sys

from src.metadata.ioc_manager import IOCManager
from src.metadata.taxonomy_repository import build_taxonomy_tree


def test_build_taxonomy_tree_filters_empty_and_keeps_expected_keys():
    rows = [
        {
            "order_cn": "雀形目",
            "order_sci": "Passeriformes",
            "family_cn": "雀科",
            "family_sci": "Passeridae",
            "genus_cn": "麻雀属",
            "genus_sci": "Passer",
            "scientific_name": "Passer montanus",
            "chinese_name": "麻雀",
            "english_name": "Eurasian Tree Sparrow",
            "photo_count": 2,
        },
        {
            "order_cn": "雀形目",
            "order_sci": "Passeriformes",
            "family_cn": "鸦科",
            "family_sci": "Corvidae",
            "genus_cn": "喜鹊属",
            "genus_sci": "Pica",
            "scientific_name": "Pica pica",
            "chinese_name": "喜鹊",
            "english_name": "Eurasian Magpie",
            "photo_count": 0,
        },
    ]

    full = build_taxonomy_tree(rows, include_empty=True)
    assert len(full) == 1
    assert full[0]["families_count"] == 2
    assert full[0]["photo_count"] == 2

    non_empty = build_taxonomy_tree(rows, include_empty=False)
    assert len(non_empty) == 1
    assert non_empty[0]["families_count"] == 1
    assert non_empty[0]["families"][0]["genera"][0]["species"][0]["scientific_name"] == "Passer montanus"


def test_taxonomy_and_photo_repositories_work_directly(tmp_path):
    mgr = IOCManager(
        str(tmp_path / "repo.db"),
        source_base_dir=str(tmp_path / "src"),
        processed_base_dir=str(tmp_path / "out"),
    )
    try:
        mgr.conn.executemany(
            """
            INSERT INTO taxonomy (
                scientific_name, chinese_name, family_cn, order_cn,
                genus_cn, genus_sci, family_sci, order_sci, english_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("Passer montanus", "麻雀", "雀科", "雀形目", "麻雀属", "Passer", "Passeridae", "Passeriformes", "Tree Sparrow"),
                ("Parus minor", "大山雀", "山雀科", "雀形目", "山雀属", "Parus", "Paridae", "Passeriformes", "Great Tit"),
            ],
        )
        mgr.conn.commit()

        photo_id = mgr.photo_repo.add_photo_record(
            {
                "file_path": str(tmp_path / "out" / "sparrow.jpg"),
                "original_path": str(tmp_path / "src" / "sparrow.jpg"),
                "filename": "sparrow.jpg",
                "file_hash": "hash-sparrow",
                "captured_date": "20261205",
                "location_tag": "Beijing",
                "primary_bird_cn": "麻雀",
                "scientific_name": "Passer montanus",
                "confidence_score": 0.95,
                "width": 640,
                "height": 640,
            }
        )
        assert isinstance(photo_id, int)
        assert mgr.photo_repo.check_hash_exists("hash-sparrow") is True
        assert mgr.photo_repo.get_all_hashes() == {"hash-sparrow"}

        tree = mgr.taxonomy_repo.get_taxonomy_tree(include_empty=False, date_filter="20261205")
        assert len(tree) == 1
        assert tree[0]["photo_count"] == 1

        mgr.photo_repo.update_photo_species(photo_id, "Parus minor", "大山雀")
        stats = {row["scientific_name"]: row["photo_count"] for row in mgr.taxonomy_repo.get_species_stats_fast(min_count=0)}
        assert stats["Passer montanus"] == 0
        assert stats["Parus minor"] == 1
    finally:
        mgr.close()


def test_importing_ioc_manager_does_not_import_pandas():
    proc = subprocess.run(
        [sys.executable, "-c", "import sys, src.metadata.ioc_manager; assert 'pandas' not in sys.modules"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
