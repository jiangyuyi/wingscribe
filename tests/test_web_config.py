import asyncio

import yaml

from src.web import app as web_module


def test_new_database_is_visible_in_basic_settings_and_saved(web_app, tmp_path, monkeypatch):
    from src.web import config_service
    from src.utils import settings
    monkeypatch.setattr(settings.sys, 'platform', 'win32')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'user-data'))
    base = tmp_path / 'installation'
    expected = str(tmp_path / 'user-data/WingScribe/data/wingscribe.db')
    result = config_service.get_config(base, web_app.get_config_definition)
    assert result['config']['paths']['db_path'] == expected
    assert any(item['key'] == 'db_path' for item in result['definition']['basic']['paths'])
    assert not any(item['key'] == 'db_path' for item in result['definition']['advanced']['paths'])
    assert not (tmp_path / 'user-data').exists()
    req = web_module.SaveConfigRequest(configs=[
        web_module.ConfigItem(section='paths', key='sources[0].path', value=str(tmp_path / 'source')),
        web_module.ConfigItem(section='paths', key='output.root_dir', value=str(tmp_path / 'output')),
    ])
    assert config_service.save_config(req, base, web_app.set_nested_value)['status'] == 'saved'
    saved = yaml.safe_load((base / 'config/settings.yaml').read_text(encoding='utf8'))
    assert saved['paths']['db_path'] == expected


def test_existing_database_location_is_preserved_in_settings(web_app, tmp_path):
    from src.web import config_service
    target = tmp_path / 'config/settings.yaml'
    target.parent.mkdir()
    for path, expected in [('data/db/old.db', 'data/db/old.db'), ('', str(tmp_path / 'data/db/wingscribe.db'))]:
        target.write_text(yaml.safe_dump({'paths': {'db_path': path}}), encoding='utf8')
        before = target.read_bytes()
        result = config_service.get_config(tmp_path, web_app.get_config_definition)
        assert result['config']['paths']['db_path'] == expected
        assert target.read_bytes() == before


def test_set_nested_value_supports_array_indexes(web_app):
    target = {"paths": {}}

    web_app.set_nested_value(target, "paths.sources[0].path", "D:/photos")
    web_app.set_nested_value(target, "paths.output.root_dir", "D:/processed")

    assert target == {
        "paths": {
            "sources": [{"path": "D:/photos"}],
            "output": {"root_dir": "D:/processed"},
        }
    }


def test_save_config_writes_nested_values_and_type_converts(web_app, tmp_path, monkeypatch):
    monkeypatch.setattr(web_app, "BASE_DIR", tmp_path)

    request = web_module.SaveConfigRequest(
        configs=[
            web_module.ConfigItem(section="paths", key="sources[0].path", value="D:/photos"),
            web_module.ConfigItem(section="paths", key="output.root_dir", value="D:/processed"),
            web_module.ConfigItem(section="web", key="port", value="9000", type="int"),
            web_module.ConfigItem(section="processing", key="skip_blurry", value="true", type="bool"),
        ],
        restart=False,
    )

    response = asyncio.run(web_app.save_config(request))

    assert response == {"status": "saved", "hot_reloaded": True}

    saved_config = yaml.safe_load((tmp_path / "config" / "settings.yaml").read_text(encoding="utf-8"))
    assert saved_config["paths"]["sources"][0]["path"] == "D:/photos"
    assert saved_config["paths"]["output"]["root_dir"] == "D:/processed"
    assert saved_config["web"]["port"] == 9000
    assert saved_config["processing"]["skip_blurry"] is True


def test_save_config_marks_restart_required_when_db_path_changes(web_app, tmp_path, monkeypatch):
    monkeypatch.setattr(web_app, "BASE_DIR", tmp_path)
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "settings.yaml").write_text(
        yaml.dump({"paths": {"db_path": "data/db/old.db", "sources": [{"path": str(tmp_path / "source")}], "output": {"root_dir": str(tmp_path / "output")}}}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    request = web_module.SaveConfigRequest(
        configs=[
            web_module.ConfigItem(section="paths", key="db_path", value=str(tmp_path / "data" / "db" / "new.db")),
        ],
        restart=False,
    )

    response = asyncio.run(web_app.save_config(request))

    assert response == {"status": "saved", "restart_required": True, "db_path_changed": True}

    saved_config = yaml.safe_load((config_dir / "settings.yaml").read_text(encoding="utf-8"))
    assert saved_config["paths"]["db_path"] == str(tmp_path / "data" / "db" / "new.db")


def test_failed_atomic_save_preserves_original(web_app, tmp_path, monkeypatch):
    from src.web import config_service
    from src.utils.settings import first_run_defaults
    config = first_run_defaults()
    config["paths"]["sources"][0]["path"] = str(tmp_path / "source")
    config["paths"]["output"]["root_dir"] = str(tmp_path / "output")
    config["custom_extension"] = {"keep": True}
    target = tmp_path / "config/settings.yaml"
    target.parent.mkdir()
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    original = target.read_bytes()
    monkeypatch.setattr(config_service.os, "replace", lambda *args: (_ for _ in ()).throw(OSError()))
    response = config_service.save_config(web_module.SaveConfigRequest(configs=[], restart=False), tmp_path, web_app.set_nested_value)
    assert response["status"] == "error"
    assert target.read_bytes() == original
    assert list(target.parent.iterdir()) == [target]


def test_invalid_save_does_not_create_config_directory(web_app, tmp_path):
    from src.web import config_service
    request = web_module.SaveConfigRequest(configs=[web_module.ConfigItem(section="web", key="port", value="70000", type="int")])
    assert config_service.save_config(request, tmp_path, web_app.set_nested_value)["status"] == "error"
    assert not (tmp_path / "config").exists()


def test_malformed_yaml_remains_available_for_repair(web_app, tmp_path):
    from src.web import config_service
    target = tmp_path / "config/settings.yaml"
    target.parent.mkdir()
    target.write_text("paths: [", encoding="utf-8")
    result = config_service.get_config(tmp_path, lambda: {"basic": {}})
    assert result["error"]
    assert result["definition"] == {"basic": {}}
    assert config_service.save_config(web_module.SaveConfigRequest(configs=[]), tmp_path, web_app.set_nested_value)["status"] == "error"
    assert target.read_text(encoding="utf-8") == "paths: ["


def test_setup_mode_blocks_processing_without_initializing_database(web_app, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(web_app, "startup_errors", ["Invalid settings"])
    monkeypatch.setattr(web_app, "init_app_db", lambda: (_ for _ in ()).throw(AssertionError("Must not initialize")))
    with TestClient(web_app.app) as client:
        assert client.post("/api/pipeline/start").status_code == 409
        assert client.get("/settings").status_code == 200


def test_path_probe_preserves_existing_named_file(tmp_path):
    from src.web.config_service import validate_config_path
    sentinel = tmp_path / ".wingscribe_write_test"
    sentinel.write_text("keep", encoding="utf-8")
    assert validate_config_path(str(tmp_path))["can_write"]
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_first_run_save_hot_reloads_and_unlocks_stats_without_restart(tmp_path):
    from fastapi.testclient import TestClient
    from src.web.app import create_app

    src_a = tmp_path / "src_a"
    src_b = tmp_path / "src_b"
    out_dir = tmp_path / "output"
    src_a.mkdir()
    src_b.mkdir()
    out_dir.mkdir()

    app = create_app(tmp_path)
    with TestClient(app) as client:
        # Unconfigured GET /admin redirects to /settings
        redir = client.get("/admin", follow_redirects=False)
        assert redir.status_code == 302
        assert redir.headers["location"] == "/settings"

        resp = client.post(
            "/api/config/save",
            json={
                "configs": [
                    {"section": "paths", "key": "output.root_dir", "value": str(out_dir), "type": "string"},
                    {"section": "recognition", "key": "local.model_type", "value": "bioclip-2", "type": "string"},
                ],
                "sources": [
                    {"path": str(src_a), "enabled": True, "recursive": True, "structure_pattern": ""},
                    {"path": str(src_b), "enabled": True, "recursive": False, "structure_pattern": "(?P<date>\\d{8})"},
                ],
                "restart": False,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data == {"status": "saved", "hot_reloaded": True}
        assert len(app.state.runtime.source_dirs) == 2
        assert app.state.runtime.task_manager._config_snapshot["paths"]["sources"][1]["recursive"] is False

        # Stats immediately available after hot-reload without restarting server
        stats_resp = client.get("/api/stats")
        assert stats_resp.status_code == 200
        assert stats_resp.json() == {"total_photos": 0, "total_species": 0}


def test_web_port_change_requires_restart(tmp_path):
    from fastapi.testclient import TestClient
    from src.web.app import create_app

    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()
    out.mkdir()
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "settings.yaml").write_text(
        yaml.safe_dump(
            {
                "paths": {"sources": [{"path": str(src)}], "output": {"root_dir": str(out)}},
                "web": {"host": "127.0.0.1", "port": 8000},
            }
        ),
        encoding="utf-8",
    )

    app = create_app(tmp_path)
    with TestClient(app) as client:
        resp = client.post(
            "/api/config/save",
            json={
                "configs": [{"section": "web", "key": "port", "value": "8099", "type": "int"}],
                "restart": False,
            },
        )
        assert resp.status_code == 200
        assert resp.json() == {"status": "saved", "restart_required": True, "web_bind_changed": True}


def test_secrets_saved_separately_and_masked_on_get_config(tmp_path):
    from fastapi.testclient import TestClient
    from src.web.app import create_app

    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()
    out.mkdir()

    app = create_app(tmp_path)
    with TestClient(app) as client:
        save_resp = client.post(
            "/api/config/save",
            json={
                "configs": [
                    {"section": "paths", "key": "output.root_dir", "value": str(out), "type": "string"},
                    {"section": "recognition", "key": "mode", "value": "dongniao", "type": "string"},
                ],
                "sources": [{"path": str(src), "enabled": True, "recursive": True}],
                "secrets": {"dongniao": {"url": "https://dn.example/api", "key": "super-secret-9876", "clear_key": False}},
            },
        )
        assert save_resp.status_code == 200

        settings_text = (tmp_path / "config" / "settings.yaml").read_text(encoding="utf-8")
        assert "super-secret-9876" not in settings_text
        secrets_saved = yaml.safe_load((tmp_path / "config" / "secrets.yaml").read_text(encoding="utf-8"))
        assert secrets_saved["recognition"]["dongniao"]["key"] == "super-secret-9876"

        # GET /api/config must return masked key, never plaintext
        cfg_resp = client.get("/api/config").json()
        assert "super-secret-9876" not in str(cfg_resp)
        assert cfg_resp["secrets_meta"]["dongniao"] == {
            "url": "https://dn.example/api",
            "has_key": True,
            "key_masked": "****9876",
        }

        # Saving again with blank key preserves existing key
        client.post(
            "/api/config/save",
            json={
                "configs": [{"section": "paths", "key": "output.root_dir", "value": str(out), "type": "string"}],
                "sources": [{"path": str(src), "enabled": True, "recursive": True}],
                "secrets": {"dongniao": {"url": "https://dn.example/v2", "key": "", "clear_key": False}},
            },
        )
        secrets_after = yaml.safe_load((tmp_path / "config" / "secrets.yaml").read_text(encoding="utf-8"))
        assert secrets_after["recognition"]["dongniao"]["key"] == "super-secret-9876"
        assert secrets_after["recognition"]["dongniao"]["url"] == "https://dn.example/v2"


def test_admin_and_settings_pages_render_offline_studio_ui(tmp_path):
    from fastapi.testclient import TestClient
    from src.web.app import create_app

    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()
    out.mkdir()

    app = create_app(
        tmp_path,
        config_override={
            "paths": {"sources": [{"path": str(src)}], "output": {"root_dir": str(out)}, "db_path": str(tmp_path / "db.sqlite")}
        },
    )
    with TestClient(app) as client:
        admin_page = client.get("/admin")
        assert admin_page.status_code == 200
        assert "cdn.bootcdn.net" not in admin_page.text
        assert 'id="task-state"' in admin_page.text
        assert 'id="stop-btn"' in admin_page.text
        assert 'id="rebuild-stats-btn"' in admin_page.text
        assert 'id="folder-tree"' in admin_page.text
        assert '/lib/folder_selection.js' in admin_page.text
        assert '/lib/js/admin.js?v=20261206-1' in admin_page.text
        assert 'id="task-summary"' in admin_page.text
        assert 'id="folder-selection-hint"' in admin_page.text
        assert 'id="date-tab"' not in admin_page.text
        assert 'id="date-range-panel"' not in admin_page.text

        settings_page = client.get("/settings")
        assert settings_page.status_code == 200
        assert "cdn.bootcdn.net" not in settings_page.text
        assert 'id="sources-list"' in settings_page.text
