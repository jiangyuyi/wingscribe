import gc
import os
import shutil
import sqlite3
from pathlib import Path
from src.metadata.taxonomy_catalogue import ensure_taxonomy
from src.storage.sqlite_conn import open_sqlite


def admin_dashboard(request, templates, is_paths_configured, get_stats):
    if not is_paths_configured():
        return templates.TemplateResponse(
            request=request,
            name="settings.html",
            context={"request": request, "is_first_run": False},
        )
    stats = get_stats()
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={"request": request, "stats": stats},
    )


def get_stats(get_db_conn):
    conn = get_db_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FROM photos")
        total_photos = cursor.fetchone()[0]
        cursor.execute(
            """
            SELECT COUNT(DISTINCT scientific_name) FROM photos
            WHERE scientific_name IS NOT NULL
              AND TRIM(scientific_name) != ''
              AND scientific_name NOT IN ('Uncertain', 'NoDetection')
              AND COALESCE(label_source, 'automatic') != 'no_detection'
            """
        )
        total_species = cursor.fetchone()[0]
    except Exception:
        total_photos = 0
        total_species = 0
    finally:
        conn.close()

    return {
        "total_photos": total_photos,
        "total_species": total_species,
    }


def get_scan_history(create_db_manager):
    manager = create_db_manager()
    try:
        return manager.get_recent_scans(limit=10)
    finally:
        manager.close()


def _has_unresolved_quarantine(db_path: Path) -> bool:
    if not db_path.exists():
        return False
    conn = open_sqlite(db_path, mode="ro")
    try:
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quarantine_items'"
        ).fetchone()
        if not has_table:
            return False
        unresolved = conn.execute(
            "SELECT 1 FROM quarantine_items WHERE state != 'restored' LIMIT 1"
        ).fetchone()
        return unresolved is not None
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()


def reset_system(
    config,
    base_dir,
    db_path,
    processed_dir,
    init_app_db,
    create_db_manager,
    logger,
    task_manager=None,
    culling_service=None,
):
    if task_manager is not None and getattr(task_manager, "is_running", False):
        return {"status": "error", "detail": "流水线正在运行，请先停止后再重置系统"}
    if culling_service is not None and getattr(culling_service, "current", {}).get("running"):
        return {"status": "error", "detail": "选片任务正在运行，请等待完成后再重置系统"}
    try:
        if _has_unresolved_quarantine(db_path):
            return {
                "status": "error",
                "detail": "存在尚未恢复的隔离原片，请先在选片页面恢复隔离原片后再重置系统",
            }
        source_paths = []
        sources_config = config.get("paths", {}).get("sources", [])
        for src in sources_config:
            src_path = src.get("path", "")
            if src_path:
                source_paths.append(Path(src_path).absolute())

        protected_paths = set(source_paths)
        protected_paths.add(base_dir.absolute())

        logger.warning(f"Factory reset: Protected paths: {protected_paths}")

        if db_path.exists():
            gc.collect()
            temp_path = db_path.with_suffix(".db.del")
            try:
                if temp_path.exists():
                    os.remove(temp_path)
                os.rename(db_path, temp_path)
                os.remove(temp_path)
                for suffix in ("-wal", "-shm"):
                    sidecar = Path(str(db_path) + suffix)
                    if sidecar.exists():
                        sidecar.unlink()
            except Exception as exc:
                logger.error("Failed to remove database during reset: %s", exc)
                return {"status": "error", "detail": f"无法删除数据库文件，请检查是否有进程占用: {exc}"}

        processed_abs = processed_dir.absolute()
        if processed_dir.exists() and processed_abs not in protected_paths:
            for item in processed_dir.iterdir():
                try:
                    if item.is_file():
                        item.unlink()
                    elif item.is_dir():
                        shutil.rmtree(item)
                except Exception:
                    pass
        else:
            logger.warning(
                f"Skipped clearing processed_dir (protected or not exists): {processed_dir}"
            )

        init_app_db()

        mgr = create_db_manager()
        try:
            ensure_taxonomy(mgr, config, base_dir)
        finally:
            mgr.close()

        return {"status": "success"}
    except Exception as e:
        return {"status": "error", "detail": str(e)}


def rebuild_species_stats(create_db_manager):
    manager = None
    try:
        manager = create_db_manager()
        manager.rebuild_species_stats()
        return {"status": "success", "message": "Species stats table rebuilt"}
    except Exception as e:
        return {"status": "error", "detail": str(e)}
    finally:
        if manager is not None:
            manager.close()
