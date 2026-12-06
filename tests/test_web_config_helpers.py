from src.web import app as web_module
from src.web import config_helpers


def test_app_reexports_config_helpers(web_app):
    assert web_app.get_config_definition is config_helpers.get_config_definition
    assert web_app.get_nested_value is config_helpers.get_nested_value
    assert web_app.set_nested_value is config_helpers.set_nested_value


def test_get_nested_value_returns_none_for_non_dict_branch():
    assert config_helpers.get_nested_value({"paths": []}, "paths.output.root_dir") is None


def test_config_definition_uses_expected_chinese_labels():
    definition = config_helpers.get_config_definition()

    assert definition["basic"]["paths"][0]["label"] == "照片基准目录"
    assert definition["basic"]["paths"][0]["description"] == "照片源目录（必填，使用绝对路径）"
    assert definition["basic"]["web"][0]["label"] == "监听地址"


def test_config_definition_exposes_quality_modes():
    processing = config_helpers.get_config_definition()["advanced"]["processing"]
    quality_mode = next(item for item in processing if item["key"] == "quality_mode")
    fallback_imgsz = next(item for item in processing if item["key"] == "fallback_detect_imgsz")
    no_detection_policy = next(item for item in processing if item["key"] == "no_detection_policy")

    assert quality_mode["type"] == "select"
    assert quality_mode["default"] == "score_only"
    assert quality_mode["options"] == ["score_only", "legacy_reject", "disabled"]
    assert fallback_imgsz["default"] == 1280
    assert no_detection_policy["default"] == "record_with_hint"
    assert no_detection_policy["options"] == ["record_with_hint", "record_only", "skip"]


def test_settings_ui_exposes_inference_batch_size_and_mps_device():
    from pathlib import Path

    definition = config_helpers.get_config_definition()
    device_field = next(item for item in definition["advanced"]["processing"] if item["key"] == "device")
    batch_field = next(
        item for item in definition["advanced"]["recognition"] if item["key"] == "local.inference_batch_size"
    )
    region_field = next(
        item for item in definition["advanced"]["recognition"] if item["key"] == "region_filter"
    )
    assert any(item["key"] == "db_path" for item in definition["basic"]["paths"])
    assert any(item["key"] == "china_catalogue_path" for item in definition["advanced"]["paths"])
    assert "global" in region_field["options"]
    assert "mps" in device_field["options"]
    assert batch_field["default"] == 16

    js_text = Path("src/web/static/js/settings.js").read_text(encoding="utf-8")
    assert "recognition.local.inference_batch_size" in js_text
    assert "processing.fallback_detect_imgsz" in js_text
    assert "processing.no_detection_policy" in js_text
    assert "'mps'" in js_text or '"mps"' in js_text
    assert "paths.china_catalogue_path" in js_text
    assert "'global'" in js_text or '"global"' in js_text
    assert "save: true" in js_text
