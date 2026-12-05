"""Legacy IOC Excel and CSV taxonomy importer with lazy pandas loading."""
import logging
from pathlib import Path
from typing import Dict

from .taxonomy_catalogue import current_release


def load_genus_mapping(cn_excel_path: str) -> Dict[str, str]:
    """Load genus Chinese-name mapping from an Excel workbook."""
    import pandas as pd

    logging.info(f"Loading genus mapping from {cn_excel_path}...")
    try:
        df = pd.read_excel(cn_excel_path, engine="openpyxl")
        df.columns = [c.strip() for c in df.columns]

        mapping = {}
        for _, row in df.iterrows():
            genus_sci = str(row.get("属拉丁名", "")).strip()
            genus_cn = str(row.get("属中文名", "")).strip()
            if genus_sci and genus_cn and genus_sci != "nan" and genus_cn != "nan":
                mapping[genus_sci] = genus_cn

        logging.info(f"Loaded {len(mapping)} genus mappings")
        return mapping
    except Exception as exc:
        logging.error(f"Failed to load genus mapping: {exc}")
        return {}


def load_csv_mapping(csv_path: str, sci_col: str, cn_col: str) -> Dict[str, str]:
    """Load a scientific-to-Chinese taxonomy mapping from CSV."""
    import pandas as pd

    try:
        for encoding in ("utf-8-sig", "utf-8", "gbk", "gb2312"):
            try:
                df = pd.read_csv(csv_path, encoding=encoding)
                if sci_col in df.columns and cn_col in df.columns:
                    mapping = {}
                    for _, row in df.iterrows():
                        sci = str(row[sci_col]).strip()
                        cn = str(row[cn_col]).strip()
                        if sci and cn and sci != "nan" and cn != "nan":
                            mapping[sci] = cn
                    logging.info(f"Loaded {len(mapping)} mappings from {csv_path}")
                    return mapping
            except Exception:
                continue
        logging.warning(f"Failed to load mapping from {csv_path}")
        return {}
    except Exception as exc:
        logging.error(f"Error loading CSV mapping {csv_path}: {exc}")
        return {}


def read_excel_as_dataframe(excel_path: str):
    """Read an IOC Excel file by parsing XML directly to preserve Chinese text."""
    import os
    import shutil
    import tempfile
    import xml.etree.ElementTree as ET
    import zipfile
    import pandas as pd

    temp_dir = tempfile.mkdtemp()
    try:
        with zipfile.ZipFile(excel_path, "r") as zf:
            zf.extractall(temp_dir)

        shared_strings_path = os.path.join(temp_dir, "xl", "sharedStrings.xml")
        if not os.path.exists(shared_strings_path):
            return pd.read_excel(excel_path)

        ns = {"sst": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        strings = []
        for item in ET.parse(shared_strings_path).getroot().findall(".//sst:si", ns):
            texts = [t.text for t in item.findall(".//sst:t", ns) if t.text]
            strings.append("".join(texts))

        sheet_path = os.path.join(temp_dir, "xl", "worksheets", "sheet1.xml")
        if not os.path.exists(sheet_path):
            return pd.read_excel(excel_path)

        rows = ET.parse(sheet_path).getroot().findall(".//sst:row", ns)
        if not rows:
            return pd.read_excel(excel_path)

        header = []
        for cell in rows[0].findall("sst:c", ns):
            v = cell.find("sst:v", ns)
            if v is not None and v.text:
                try:
                    idx = int(v.text)
                    header.append(strings[idx] if idx < len(strings) else "")
                except Exception:
                    header.append("")
            else:
                inline = cell.find("sst:is/sst:t", ns)
                header.append(inline.text if inline is not None else "")

        data = []
        for row in rows[1:]:
            row_data = {}
            for i, cell in enumerate(row.findall("sst:c", ns)):
                if i >= len(header):
                    break
                v = cell.find("sst:v", ns)
                if v is not None and v.text:
                    try:
                        idx = int(v.text)
                        row_data[header[i]] = strings[idx] if idx < len(strings) else ""
                    except Exception:
                        row_data[header[i]] = ""
                else:
                    inline = cell.find("sst:is/sst:t", ns)
                    row_data[header[i]] = inline.text if inline is not None else ""
            if row_data:
                data.append(row_data)

        return pd.DataFrame(data)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _auto_load_mapping(refs: Path, names: tuple[str, ...], sci_col: str, cn_col: str) -> Dict[str, str] | None:
    for filename in names:
        candidate = refs / filename
        if candidate.exists():
            return load_csv_mapping(str(candidate), sci_col, cn_col)
    return None


def import_from_excel(
    conn,
    excel_path: str,
    genus_mapping: Dict[str, str] = None,
    order_mapping: Dict[str, str] = None,
    family_mapping: Dict[str, str] = None,
    refs_dir: str = None,
    *,
    read_excel_fn=None,
) -> None:
    """Import legacy IOC taxonomy rows into an unversioned `taxonomy` table."""
    import pandas as pd

    logging.info(f"Importing taxonomy from {excel_path}...")
    if current_release(conn):
        raise ValueError("Cannot overwrite a versioned catalogue with legacy IOC data")

    if refs_dir:
        refs = Path(refs_dir)
        genus_mapping = genus_mapping or _auto_load_mapping(
            refs, ("bird_genus_mapping_complete.csv", "bird_genus_mapping.csv"), "Genus_SCI", "Genus_CN"
        )
        order_mapping = order_mapping or _auto_load_mapping(
            refs, ("bird_order_mapping_complete.csv", "bird_order_mapping.csv"), "Order_SCI", "Order_CN"
        )
        family_mapping = family_mapping or _auto_load_mapping(
            refs, ("bird_family_mapping_complete.csv", "bird_family_mapping.csv"), "Family_SCI", "Family_CN"
        )

    if genus_mapping:
        logging.info(f"Using genus mapping with {len(genus_mapping)} entries")
    if order_mapping:
        logging.info(f"Using order mapping with {len(order_mapping)} entries")
    if family_mapping:
        logging.info(f"Using family mapping with {len(family_mapping)} entries")

    try:
        reader = read_excel_fn or read_excel_as_dataframe
        df = reader(excel_path)
        if df is not None and not df.empty:
            df.columns = [str(c).strip() if hasattr(c, "strip") else str(c) for c in df.columns]
        else:
            logging.warning("Failed to read Excel file, using pandas fallback")
            df = pd.read_excel(excel_path)
            df.columns = [str(c).strip() if hasattr(c, "strip") else str(c) for c in df.columns]

        def safe_str(val):
            if pd.isna(val):
                return ""
            if hasattr(val, "strip"):
                return str(val).strip()
            return str(val)

        records = []
        for _, row in df.iterrows():
            sci = safe_str(row.get("IOC_15.1", ""))
            cn = safe_str(row.get("Chinese", ""))
            fam_sci = safe_str(row.get("Family", ""))
            ord_sci = safe_str(row.get("Order", ""))
            eng = safe_str(row.get("English", ""))

            if sci and sci != "nan":
                parts = sci.split()
                genus_sci = parts[0] if parts else ""
                genus_cn = genus_mapping.get(genus_sci, "") if genus_mapping else ""
                family_cn = family_mapping.get(fam_sci, "") if family_mapping else ""
                order_cn = order_mapping.get(ord_sci, "") if order_mapping else ""

                records.append(
                    (
                        sci,
                        cn,
                        family_cn or fam_sci,
                        order_cn or ord_sci,
                        genus_cn or genus_sci,
                        genus_sci,
                        fam_sci,
                        ord_sci,
                        eng,
                    )
                )

        conn.executemany(
            """
            INSERT OR REPLACE INTO taxonomy
            (scientific_name, chinese_name, family_cn, order_cn,
             genus_cn, genus_sci, family_sci, order_sci, english_name)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            records,
        )
        conn.commit()
        logging.info(f"Successfully imported {len(records)} species into taxonomy.")
    except Exception as exc:
        logging.error(f"Failed to import Excel: {exc}")
