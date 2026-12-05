import asyncio
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import yaml

from src.utils.settings import first_run_defaults, new_user_defaults, shape_errors, with_defaults
from src.utils.config_loader import load_config, validate_paths_config


def _read_secrets_meta(base_dir: Path) -> dict:
    secrets_path = base_dir / "config" / "secrets.yaml"
    meta = {"dongniao": {"url": "", "has_key": False, "key_masked": ""}}
    if not secrets_path.exists():
        return meta
    try:
        data = yaml.safe_load(secrets_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return meta
        dongniao = data.get("recognition", {}).get("dongniao", {})
        if isinstance(dongniao, dict):
            url = str(dongniao.get("url") or "")
            key = str(dongniao.get("key") or "")
            masked = ("****" + key[-4:]) if len(key) >= 4 else ("****" if key else "")
            meta["dongniao"] = {"url": url, "has_key": bool(key), "key_masked": masked}
    except (OSError, yaml.YAMLError, AttributeError):
        pass
    return meta


def _save_secrets(base_dir: Path, secrets_payload: dict) -> None:
    secrets_path = base_dir / "config" / "secrets.yaml"
    current = {}
    if secrets_path.exists():
        try:
            loaded = yaml.safe_load(secrets_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                current = loaded
        except (OSError, yaml.YAMLError):
            current = {}

    dongniao_in = secrets_payload.get("dongniao")
    if isinstance(dongniao_in, dict):
        rec = current.setdefault("recognition", {})
        if not isinstance(rec, dict):
            rec = {}
            current["recognition"] = rec
        dn = rec.setdefault("dongniao", {})
        if not isinstance(dn, dict):
            dn = {}
            rec["dongniao"] = dn
        if "url" in dongniao_in and dongniao_in["url"] is not None:
            dn["url"] = str(dongniao_in["url"]).strip()
        if dongniao_in.get("clear_key"):
            dn["key"] = ""
        elif isinstance(dongniao_in.get("key"), str) and dongniao_in["key"].strip():
            dn["key"] = dongniao_in["key"].strip()

    secrets_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=secrets_path.parent,
            prefix=".secrets-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            yaml.safe_dump(current, stream, allow_unicode=True, sort_keys=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, secrets_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def get_config(base_dir: Path, definition_provider):
    config_path = base_dir / "config" / "settings.yaml"
    result = {
        "config": new_user_defaults(),
        "definition": definition_provider(),
        "is_first_run": not config_path.exists(),
        "secrets_meta": _read_secrets_meta(base_dir),
    }
    if not config_path.exists():
        return result
    try:
        current = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        current = {} if current is None else current
        if shape_errors(current):
            raise ValueError("Invalid configuration shape")
        displayed = current
        if not current.get('paths', {}).get('db_path'):
            displayed.setdefault('paths', {})['db_path'] = str((base_dir / 'data/db/wingscribe.db').absolute())
        result["config"] = displayed
    except (OSError, ValueError, yaml.YAMLError):
        result["error"] = "配置文件格式错误或无法读取，请修复 settings.yaml 后重试；原文件未修改。"
    return result


def save_config(req, base_dir: Path, set_nested_value):
    config_path = base_dir / "config" / "settings.yaml"
    existed = config_path.exists()
    try:
        current = (yaml.safe_load(config_path.read_text(encoding="utf-8"))
                   if existed else new_user_defaults())
        current = {} if current is None else current
        if shape_errors(current):
            raise ValueError("Invalid configuration shape")
    except (OSError, ValueError, yaml.YAMLError):
        return {"status": "error", "error": "原配置无法读取或格式错误，请先修复 settings.yaml；原文件未修改。"}

    default_legacy_db = str((base_dir / "data/db/wingscribe.db").absolute())
    old_db_path = (current.get("paths", {}).get("db_path") or "") or (default_legacy_db if existed else "")
    old_host = current.get("web", {}).get("host", "127.0.0.1")
    old_port = current.get("web", {}).get("port", 8000)
    try:
        for item in req.configs:
            value = item.value
            if item.type == "int":
                value = int(value)
            elif item.type == "float":
                value = float(value)
            elif item.type == "bool":
                if value.lower() not in ("true", "yes", "1", "on", "false", "no", "0", "off"):
                    raise ValueError("Invalid boolean")
                value = value.lower() in ("true", "yes", "1", "on")
            set_nested_value(current, f"{item.section}.{item.key}", value)
        sources_payload = getattr(req, "sources", None)
        if sources_payload is not None:
            normalized_sources = []
            for src in sources_payload:
                if not isinstance(src, dict):
                    raise ValueError("Invalid source item")
                entry = {
                    "path": str(src.get("path") or "").strip(),
                    "recursive": bool(src.get("recursive", True)),
                    "enabled": bool(src.get("enabled", True)),
                }
                pattern = str(src.get("structure_pattern") or "").strip()
                if pattern:
                    entry["structure_pattern"] = pattern
                normalized_sources.append(entry)
            current.setdefault("paths", {})["sources"] = normalized_sources

        if not current.get('paths', {}).get('db_path'):
            current.setdefault('paths', {})['db_path'] = (
                str((base_dir / 'data/db/wingscribe.db').absolute())
                if existed else new_user_defaults()['paths']['db_path']
            )
        current = with_defaults(current)
        valid, errors = validate_paths_config(current)
        if not valid:
            return {"status": "error", "error": "; ".join(errors)}
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return {"status": "error", "error": "配置字段格式错误，请检查路径、端口和数值；原文件未修改。"}

    temporary_path = None
    try:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=config_path.parent,
                                         prefix=".settings-", suffix=".tmp", delete=False) as stream:
            temporary_path = Path(stream.name)
            yaml.safe_dump(current, stream, allow_unicode=True, sort_keys=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, config_path)
        secrets_payload = getattr(req, "secrets", None)
        if isinstance(secrets_payload, dict) and secrets_payload:
            _save_secrets(base_dir, secrets_payload)
    except OSError:
        return {"status": "error", "error": "无法保存配置，请检查目录权限；原文件未修改。"}
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    if (current["paths"].get("db_path") or "") != (old_db_path or ""):
        return {"status": "saved", "restart_required": True, "db_path_changed": True}
    if existed and (current["web"].get("host") != old_host or current["web"].get("port") != old_port):
        return {"status": "saved", "restart_required": True, "web_bind_changed": True}
    if req.restart:
        return {"status": "saved", "restart_required": True}
    return {"status": "saved"}


def restart_server(base_dir: Path, config: dict, startup_host, startup_port, startup_python: str, logger):
    saved_web = {}
    try:
        saved_web = load_config(
            str(base_dir / "config/settings.yaml"),
            str(base_dir / "config/secrets.yaml"),
        ).get("web", {})
    except Exception:
        saved_web = {}

    web_conf = config.get("web", {}) if isinstance(config, dict) else {}
    host = saved_web.get("host") or startup_host or web_conf.get("host", "127.0.0.1")
    port = saved_web.get("port") or startup_port or web_conf.get("port", 8000)

    app_path = str(base_dir / "src" / "web" / "app.py")
    cmd = [startup_python, app_path, "--host", str(host), "--port", str(port)]
    spawner = [
        startup_python,
        "-c",
        "import subprocess, sys, time; time.sleep(2.0); subprocess.Popen(sys.argv[1:])",
        *cmd,
    ]

    logger.info("Restarting server with command: %s", " ".join(cmd))

    def _delayed_exit():
        time.sleep(1.0)
        logger.info("Exiting old server process")
        os._exit(0)

    try:
        subprocess.Popen(
            spawner,
            cwd=str(base_dir),
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
        )

        exit_thread = threading.Thread(target=_delayed_exit, daemon=True)
        exit_thread.start()
        return {"status": "restarting", "message": "Server restarting..."}
    except Exception as exc:
        logger.error("Failed to restart server: %s", exc)
        return {"error": str(exc)}


def validate_config_path(path: str, path_type: str = "directory"):
    try:
        p = Path(path)
        exists = p.exists()
        is_dir = p.is_dir() if exists else False
        is_file = p.is_file() if exists else False
        can_write = False
        can_read = False

        if exists:
            try:
                if is_file:
                    with open(p, "rb") as f:
                        f.read(1)
                    can_read = True
                elif is_dir:
                    next(p.iterdir(), None)
                    can_read = True
            except Exception:
                pass

            try:
                probe_dir = p if is_dir else p.parent
                with tempfile.TemporaryFile(dir=probe_dir):
                    pass
                can_write = True
            except Exception:
                pass

        return {
            "exists": exists,
            "is_directory": is_dir,
            "is_file": is_file,
            "can_write": can_write,
            "can_read": can_read,
        }
    except Exception as exc:
        return {"error": str(exc)}


def open_folder_dialog(title: str, initial_dir: str = "") -> str:
    if sys.platform == 'win32':
        from src.web import native_picker
        if not native_picker.is_interactive_desktop():
            raise RuntimeError("当前服务运行在后台非交互桌面会话中，已切换为网页目录浏览器。")
        return native_picker.choose_path('folder', title, initial_dir)
    result = {"path": None, "error": None}

    def _run_dialog():
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            folder = filedialog.askdirectory(title=title, initialdir=initial_dir or None)
            root.destroy()
            result["path"] = folder
        except Exception as exc:
            result["error"] = str(exc)

    thread = threading.Thread(target=_run_dialog)
    thread.start()
    thread.join()

    if result["error"]:
        raise Exception(result["error"])
    return result["path"]


def open_file_dialog(title: str, initial_file: str = "", file_types: str = "", save: bool = False) -> str:
    if sys.platform == 'win32':
        from src.web import native_picker
        if not native_picker.is_interactive_desktop():
            raise RuntimeError("当前服务运行在后台非交互桌面会话中，已切换为网页目录浏览器。")
        return native_picker.choose_path('save' if save else 'file', title, initial_file, file_types)
    result = {"path": None, "error": None}

    def _run_dialog():
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)

            filetypes = []
            if file_types:
                for ft in file_types.split("|"):
                    if ft:
                        filetypes.append((ft, f"*.{ft}"))

            picker = filedialog.asksaveasfilename if save else filedialog.askopenfilename
            file = picker(
                title=title,
                initialfile=initial_file or None,
                filetypes=filetypes if filetypes else [("All Files", "*.*")],
            )
            root.destroy()
            result["path"] = file
        except Exception as exc:
            result["error"] = str(exc)

    thread = threading.Thread(target=_run_dialog)
    thread.start()
    thread.join()

    if result["error"]:
        raise Exception(result["error"])
    return result["path"]


def _list_fs_roots() -> list[dict]:
    roots: list[dict] = []
    if os.name == "nt":
        try:
            import ctypes

            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            for idx in range(26):
                if bitmask & (1 << idx):
                    drive = f"{chr(65 + idx)}:\\"
                    try:
                        if os.path.isdir(drive):
                            roots.append({"label": f"{chr(65 + idx)}:", "path": drive})
                    except OSError:
                        continue
        except Exception:
            pass
    else:
        roots.append({"label": "/", "path": "/"})
        if Path("/Volumes").is_dir():
            roots.append({"label": "Volumes", "path": "/Volumes"})

    try:
        home = Path.home()
        if home.is_dir():
            roots.append({"label": f"用户目录 ({home.name})", "path": str(home)})
    except Exception:
        pass
    return roots


def list_filesystem_entries(path: str = "", kind: str = "folder", file_types: str = "") -> dict:
    """Safely browse local directories and files for the in-browser settings picker."""
    normalized_kind = "file" if kind == "file" else "folder"
    allowed_exts = {
        "." + ext.strip().lower().lstrip(".")
        for ext in (file_types or "").split("|")
        if ext.strip()
    }
    roots = _list_fs_roots()
    root_entries = [{"name": root["label"], "path": root["path"], "is_dir": True} for root in roots]

    raw_path = (path or "").strip()
    if not raw_path:
        return {"current_path": "", "parent_path": None, "roots": roots, "entries": root_entries}

    target = Path(raw_path).expanduser()
    try:
        if target.is_file():
            target = target.parent
        while not target.is_dir():
            if target.parent == target:
                break
            target = target.parent
        if target.is_dir():
            target = target.resolve()
        else:
            return {"current_path": "", "parent_path": None, "roots": roots, "entries": root_entries}
    except OSError:
        return {"current_path": "", "parent_path": None, "roots": roots, "entries": root_entries}

    skip_names = {"$RECYCLE.BIN", "System Volume Information"}
    dirs: list[dict] = []
    files: list[dict] = []
    try:
        for child in target.iterdir():
            name = child.name
            if name in skip_names:
                continue
            try:
                is_dir = child.is_dir()
                if is_dir:
                    dirs.append({"name": name, "path": str(child), "is_dir": True})
                elif normalized_kind == "file":
                    if not allowed_exts or child.suffix.lower() in allowed_exts:
                        files.append({"name": name, "path": str(child), "is_dir": False})
            except OSError:
                continue
    except OSError as exc:
        return {
            "current_path": str(target),
            "parent_path": str(target.parent) if target.parent != target else "",
            "roots": roots,
            "entries": [],
            "error": str(exc),
        }

    dirs.sort(key=lambda item: item["name"].casefold())
    files.sort(key=lambda item: item["name"].casefold())
    entries = (dirs + files)[:500]
    parent_path = str(target.parent) if target.parent != target else ""
    return {
        "current_path": str(target),
        "parent_path": parent_path,
        "roots": roots,
        "entries": entries,
    }


async def browse_folder_api(title: str = "选择文件夹", initial_path: str = ""):
    try:
        folder_path = await asyncio.to_thread(open_folder_dialog, title, initial_path)
        return {"path": folder_path}
    except Exception as exc:
        return {"error": str(exc), "path": None, "fallback": "web"}


async def browse_file_api(title: str = "选择文件", initial_path: str = "", file_types: str = "csv|db|pt", save: bool = False):
    try:
        file_path = await asyncio.to_thread(open_file_dialog, title, initial_path, file_types, save)
        return {"path": file_path}
    except Exception as exc:
        return {"error": str(exc), "path": None, "fallback": "web"}
