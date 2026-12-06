"""Taxonomy queries, hierarchy building, and precomputed species statistics."""
import logging
from typing import Dict, List, Optional


def build_taxonomy_tree(rows, *, include_empty: bool = True) -> List[Dict]:
    """Build an order -> family -> genus -> species hierarchy from flat rows."""
    orders_dict: Dict[str, Dict] = {}

    for row in rows:
        order_cn = row["order_cn"] or ""
        order_sci = row["order_sci"] or ""
        family_cn = row["family_cn"] or ""
        family_sci = row["family_sci"] or ""
        genus_cn = row["genus_cn"] or ""
        genus_sci = row["genus_sci"] or ""
        count = row["photo_count"]

        if not order_cn:
            continue

        order = orders_dict.setdefault(
            order_cn,
            {
                "order_cn": order_cn,
                "order_sci": order_sci,
                "photo_count": 0,
                "families": {},
            },
        )
        order["photo_count"] += count

        if family_cn:
            family = order["families"].setdefault(
                family_cn,
                {
                    "family_cn": family_cn,
                    "family_sci": family_sci,
                    "photo_count": 0,
                    "genera": {},
                },
            )
            family["photo_count"] += count

            if genus_sci:
                genus = family["genera"].setdefault(
                    genus_sci,
                    {
                        "genus_cn": genus_cn,
                        "genus_sci": genus_sci,
                        "photo_count": 0,
                        "species": [],
                    },
                )
                genus["photo_count"] += count
                genus["species"].append(
                    {
                        "scientific_name": row["scientific_name"],
                        "chinese_name": row["chinese_name"],
                        "english_name": row["english_name"],
                        "photo_count": count,
                    }
                )

    result: List[Dict] = []
    for _, order in sorted(orders_dict.items()):
        if not include_empty and order["photo_count"] == 0:
            continue

        families_data: List[Dict] = []
        for _, family in sorted(order["families"].items()):
            if not include_empty and family["photo_count"] == 0:
                continue

            genera_data: List[Dict] = []
            for _, genus in sorted(family["genera"].items()):
                if not include_empty and genus["photo_count"] == 0:
                    continue

                species_list = genus["species"]
                if not include_empty:
                    species_list = [sp for sp in species_list if sp["photo_count"] > 0]

                if include_empty or species_list:
                    genus["species_count"] = len(species_list)
                    genus["species"] = species_list
                    genera_data.append(genus)

            if include_empty or genera_data:
                family["genera_count"] = len(genera_data)
                family["genera"] = genera_data
                families_data.append(family)

        if include_empty or families_data:
            order["families_count"] = len(families_data)
            order["families"] = families_data
            result.append(order)

    return result


class TaxonomyRepository:
    """Read and stats operations for bird taxonomy and species counts."""

    def __init__(self, operation_connection):
        self._operation_connection = operation_connection

    def get_bird_info(self, scientific_name: str) -> Optional[Dict]:
        if not scientific_name:
            return None
        try:
            with self._operation_connection() as conn:
                row = conn.execute(
                    "SELECT * FROM taxonomy WHERE scientific_name=?",
                    (scientific_name,),
                ).fetchone()
            return dict(row) if row else None
        except Exception as exc:
            logging.warning(f"get_bird_info failed for '{scientific_name}': {exc}")
            return None

    def search_species(self, query: str, limit: int = 20) -> List[Dict]:
        q_like = f"%{query}%"
        q_start = f"{query}%"
        with self._operation_connection() as conn:
            cursor = conn.execute(
                """
                SELECT scientific_name, chinese_name,
                CASE
                    WHEN chinese_name = ? THEN 1
                    WHEN chinese_name LIKE ? THEN 2
                    WHEN chinese_name LIKE ? THEN 3
                    ELSE 4
                END as relevance
                FROM taxonomy
                WHERE scientific_name LIKE ? OR chinese_name LIKE ?
                ORDER BY relevance ASC, LENGTH(chinese_name) ASC
                LIMIT ?
                """,
                (query, q_start, q_like, q_like, q_like, limit),
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_taxonomy_tree(self, include_empty: bool = True, date_filter: str = None) -> List[Dict]:
        params = []
        count_expr = "COUNT(DISTINCT p.id)"
        if date_filter:
            count_expr = "COUNT(DISTINCT CASE WHEN p.captured_date = ? THEN p.id END)"
            params.append(date_filter)

        sql = f"""
            SELECT
                t.order_cn, t.order_sci,
                t.family_cn, t.family_sci,
                t.genus_cn, t.genus_sci,
                t.scientific_name, t.chinese_name, t.english_name,
                {count_expr} as photo_count
            FROM taxonomy t
            LEFT JOIN photos p ON t.scientific_name = p.scientific_name
            WHERE t.order_cn IS NOT NULL AND t.order_cn != ''
            GROUP BY t.scientific_name
            ORDER BY t.order_cn, t.family_cn, t.genus_cn, t.chinese_name
        """
        with self._operation_connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return build_taxonomy_tree(rows, include_empty=include_empty)

    def get_stats_by_level(self, level: str, date_filter: str = None) -> List[Dict]:
        date_where = ""
        params = []
        if date_filter:
            date_where = "AND p.captured_date = ?"
            params.append(date_filter)

        queries = {
            "order": f"""
                SELECT DISTINCT t.order_cn as name, t.order_sci as sci, COUNT(DISTINCT p.id) as count
                FROM taxonomy t
                LEFT JOIN photos p ON t.scientific_name = p.scientific_name
                WHERE t.order_cn IS NOT NULL AND t.order_cn != ''
                {date_where}
                GROUP BY t.order_cn, t.order_sci
                ORDER BY count DESC, t.order_cn
            """,
            "family": f"""
                SELECT DISTINCT t.family_cn as name, t.family_sci as sci, COUNT(DISTINCT p.id) as count
                FROM taxonomy t
                LEFT JOIN photos p ON t.scientific_name = p.scientific_name
                WHERE t.family_cn IS NOT NULL AND t.family_cn != ''
                {date_where}
                GROUP BY t.family_cn, t.family_sci
                ORDER BY count DESC, t.family_cn
            """,
            "genus": f"""
                SELECT DISTINCT t.genus_cn as name, t.genus_sci as sci, COUNT(DISTINCT p.id) as count
                FROM taxonomy t
                LEFT JOIN photos p ON t.scientific_name = p.scientific_name
                WHERE t.genus_cn IS NOT NULL AND t.genus_cn != ''
                {date_where}
                GROUP BY t.genus_cn, t.genus_sci
                ORDER BY count DESC, t.genus_cn
            """,
            "species": f"""
                SELECT t.chinese_name as name, t.scientific_name as sci, COUNT(DISTINCT p.id) as count
                FROM taxonomy t
                LEFT JOIN photos p ON t.scientific_name = p.scientific_name
                {date_where}
                GROUP BY t.chinese_name, t.scientific_name
                ORDER BY count DESC, t.chinese_name
            """,
        }
        sql = queries.get(level)
        if not sql:
            return []
        with self._operation_connection() as conn:
            return [dict(row) for row in conn.execute(sql, params)]

    def search_taxonomy(self, query: str, limit: int = 20) -> List[Dict]:
        q_like = f"%{query}%"
        results: List[Dict] = []
        with self._operation_connection() as conn:
            for level, col_cn, col_sci in (
                ("order", "order_cn", "order_sci"),
                ("family", "family_cn", "family_sci"),
                ("genus", "genus_cn", "genus_sci"),
            ):
                cursor = conn.execute(
                    f"""
                    SELECT DISTINCT '{level}' as level, {col_cn} as name_cn, {col_sci} as name_sci
                    FROM taxonomy
                    WHERE {col_cn} LIKE ?
                    ORDER BY {col_cn}
                    LIMIT ?
                    """,
                    (q_like, limit),
                )
                results.extend([dict(row) for row in cursor.fetchall()])

            cursor = conn.execute(
                """
                SELECT DISTINCT 'species' as level, chinese_name as name_cn, scientific_name as name_sci,
                CASE
                    WHEN chinese_name = ? THEN 1
                    WHEN chinese_name LIKE ? THEN 2
                    WHEN chinese_name LIKE ? THEN 3
                    ELSE 4
                END as relevance
                FROM taxonomy
                WHERE chinese_name LIKE ?
                ORDER BY relevance ASC, LENGTH(chinese_name) ASC
                LIMIT ?
                """,
                (query, f"{query}%", q_like, q_like, limit),
            )
            results.extend([dict(row) for row in cursor.fetchall()])

        return results[:limit]

    def rebuild_species_stats(self) -> None:
        logging.info("Rebuilding species stats table...")
        sql = """
            INSERT OR REPLACE INTO species_stats (
                scientific_name, photo_count, order_cn, order_sci,
                family_cn, family_sci, genus_cn, genus_sci,
                chinese_name, english_name, last_updated
            )
            SELECT
                t.scientific_name,
                COUNT(DISTINCT p.id) as photo_count,
                t.order_cn, t.order_sci,
                t.family_cn, t.family_sci,
                t.genus_cn, t.genus_sci,
                t.chinese_name, t.english_name,
                CURRENT_TIMESTAMP
            FROM taxonomy t
            LEFT JOIN photos p
              ON t.scientific_name = p.scientific_name
             AND COALESCE(p.label_source, 'automatic') != 'no_detection'
             AND p.scientific_name NOT IN ('Uncertain', 'NoDetection')
            GROUP BY t.scientific_name
        """
        with self._operation_connection(write=True) as conn:
            conn.execute(sql)
        logging.info("Species stats table rebuilt")

    def update_species_stats_for_photo(self, scientific_name: str) -> None:
        if not scientific_name or scientific_name.strip() in {"Uncertain", "NoDetection"}:
            return
        with self._operation_connection(write=True) as conn:
            self.update_species_stats_for_photo_conn(conn, scientific_name)

    @staticmethod
    def update_species_stats_for_photo_conn(conn, scientific_name: str) -> None:
        if not scientific_name or scientific_name.strip() in {"Uncertain", "NoDetection"}:
            return
        sql = """
            INSERT OR REPLACE INTO species_stats (
                scientific_name, photo_count, order_cn, order_sci,
                family_cn, family_sci, genus_cn, genus_sci,
                chinese_name, english_name, last_updated
            )
            SELECT
                t.scientific_name,
                COUNT(DISTINCT p.id) as photo_count,
                t.order_cn, t.order_sci,
                t.family_cn, t.family_sci,
                t.genus_cn, t.genus_sci,
                t.chinese_name, t.english_name,
                CURRENT_TIMESTAMP
            FROM taxonomy t
            LEFT JOIN photos p
              ON t.scientific_name = p.scientific_name
             AND COALESCE(p.label_source, 'automatic') != 'no_detection'
             AND p.scientific_name NOT IN ('Uncertain', 'NoDetection')
            WHERE t.scientific_name = ?
            GROUP BY t.scientific_name
        """
        conn.execute(sql, (scientific_name,))

    def get_species_stats_fast(self, min_count: int = 1) -> List[Dict]:
        with self._operation_connection() as conn:
            cursor = conn.execute(
                """
                SELECT * FROM species_stats
                WHERE photo_count >= ?
                ORDER BY photo_count DESC
                """,
                (min_count,),
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_taxonomy_tree_fast(self, include_empty: bool = False) -> List[Dict]:
        stats = self.get_species_stats_fast(min_count=0 if include_empty else 1)
        return build_taxonomy_tree(stats, include_empty=include_empty)
