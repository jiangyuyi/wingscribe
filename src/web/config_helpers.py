import re


def regional_catalogue_description():
    from ..metadata.avilist import DEFAULT_CATALOGUE, load_catalogue
    from ..recognition.region_filter import RegionSelector
    try:
        rows, manifest = load_catalogue(DEFAULT_CATALOGUE)
        selected = RegionSelector([r['scientific_name'] for r in rows], manifest['version']).select('china')
        return (f"auto：命中国外名称词典用全球，其余（含未知地点）用中国；china：固定中国；global/null：全球。"
                f"内置中国 {len(selected.labels)} 种，全球 {len(rows)} 种；{selected.metadata['regional_list_version']}。"
                "实际范围及候选数见任务日志；圈养海外鸟种请选 global。")
    except (OSError, ValueError, KeyError):
        return "auto：国外关键词用全球，其余用中国；内置中国名单校验失败，使用前请修复或明确选择 global。"


def get_config_definition():
    """Return the configuration schema for UI."""
    return {
        "basic": {
            "paths": [
                {
                    "key": "sources[0].path",
                    "label": "照片基准目录",
                    "description": "照片源目录（必填，使用绝对路径）",
                    "type": "path",
                    "required": True,
                },
                {
                    "key": "output.root_dir",
                    "label": "输出目录",
                    "description": "裁切输出目录（必填，使用绝对路径）",
                    "type": "path",
                    "required": True,
                },
                {
                    "key": "db_path",
                    "label": "数据库路径",
                    "description": "本机 SQLite 数据库；新安装默认保存在用户数据目录，卸载后保留。可选择已有文件或新建文件",
                    "type": "file",
                    "required": True,
                },
            ],
            "web": [
                {
                    "key": "host",
                    "label": "监听地址",
                    "description": "127.0.0.1 = 仅本机（推荐），0.0.0.0 = 允许局域网访问",
                    "type": "string",
                    "default": "127.0.0.1",
                },
                {
                    "key": "port",
                    "label": "端口号",
                    "description": "Web 服务访问端口",
                    "type": "int",
                    "default": 8000,
                },
            ],
        },
        "advanced": {
            "paths": [
                {
                    "key": "references_path",
                    "label": "参考数据目录",
                    "description": "AviList 名录及中文显示名来源文件",
                    "type": "directory",
                },
                {
                    "key": "taxonomy_catalogue_path",
                    "label": "AviList 物种名录",
                    "description": "固定版本 CSV 及同名 JSON 校验文件；留空使用内置名录",
                    "type": "file",
                },
                {
                    "key": "china_catalogue_path",
                    "label": "中国候选名录",
                    "description": "留空使用内置 Avibase 中国范围并集；自定义 CSV 必须附同名 JSON，且适配当前固定 AviList",
                    "type": "file",
                },
                {
                    "key": "model_cache_dir",
                    "label": "模型缓存目录",
                    "description": "BioCLIP 模型缓存位置",
                    "type": "directory",
                },
                {
                    "key": "china_list_taxonomy_version",
                    "label": "中国鸟种名录版本",
                    "description": "启用地域过滤时填 AviList-v2025b；留空回退全球候选",
                    "type": "string",
                    "default": "",
                },
                {
                    "key": "output.structure_template",
                    "label": "输出路径模板",
                    "description": "处理后的文件命名模板",
                    "type": "string",
                    "default": "{source_structure}/{filename}_{species_cn}_{confidence}",
                },
                {
                    "key": "output.write_back_to_source",
                    "label": "回写原图",
                    "description": "是否将元数据写回原始照片",
                    "type": "bool",
                    "default": False,
                },
            ],
            "processing": [
                {
                    "key": "device",
                    "label": "处理设备",
                    "description": "auto/cuda/mps/cpu（auto 自动检测 CUDA 或 Apple Silicon MPS）",
                    "type": "select",
                    "options": ["auto", "cuda", "mps", "cpu"],
                    "default": "auto",
                },
                {
                    "key": "yolo_model",
                    "label": "YOLO 模型",
                    "description": "鸟类检测模型",
                    "type": "string",
                    "default": "yolo26n.pt",
                },
                {
                    "key": "confidence_threshold",
                    "label": "检测置信度",
                    "description": "YOLO 检测阈值(0-1)",
                    "type": "float",
                    "default": 0.5,
                    "min": 0.0,
                    "max": 1.0,
                },
                {
                    "key": "fallback_detect_imgsz",
                    "label": "漏检高分辨率复检尺寸",
                    "description": "首次检测未找到鸟类时提高输入分辨率重试（默认 1280，填 0 关闭）",
                    "type": "int",
                    "default": 1280,
                    "min": 0,
                },
                {
                    "key": "no_detection_policy",
                    "label": "未检出鸟类处理方式",
                    "description": "record_with_hint（安全入库并附中心区域参考候选）/ record_only（仅入库待标注）/ skip（跳过不入库）",
                    "type": "select",
                    "options": ["record_with_hint", "record_only", "skip"],
                    "default": "record_with_hint",
                },
                {
                    "key": "blur_threshold",
                    "label": "模糊阈值",
                    "description": "legacy_reject 模式下低于此值的照片会被跳过",
                    "type": "float",
                    "default": 40.0,
                },
                {
                    "key": "quality_mode",
                    "label": "质量处理模式",
                    "description": "score_only（默认，仅记录质量分不跳过）、legacy_reject（兼容过滤）或 disabled（关闭计算）",
                    "type": "select",
                    "options": ["score_only", "legacy_reject", "disabled"],
                    "default": "score_only",
                },
                {
                    "key": "target_size",
                    "label": "目标尺寸",
                    "description": "图像处理目标尺寸",
                    "type": "int",
                    "default": 640,
                },
                {
                    "key": "crop_padding",
                    "label": "裁切边距",
                    "description": "鸟类裁切区域的扩展边距",
                    "type": "int",
                    "default": 200,
                },
            ],
            "recognition": [
                {
                    "key": "mode",
                    "label": "识别模式",
                    "description": "local (本地 BioCLIP) / dongniao (懂鸟 API)",
                    "type": "select",
                    "options": ["local", "dongniao"],
                    "default": "local",
                },
                {
                    "key": "local.model_type",
                    "label": "本地识别模型",
                    "description": "bioclip-2 推荐；2.5 为高精度实验模型（约 4GB）",
                    "type": "select",
                    "options": ["bioclip-2", "bioclip-2.5-vith14", "bioclip"],
                    "default": "bioclip-2",
                },
                {
                    "key": "local.inference_batch_size",
                    "label": "本地推理批大小",
                    "description": "单次前向推理的图片裁切数量，显存不足时可调小",
                    "type": "int",
                    "default": 16,
                    "min": 1,
                },
                {
                    "key": "hf_mirror",
                    "label": "HuggingFace 镜像地址",
                    "description": "国内常用 https://hf-mirror.com，留空直连官网",
                    "type": "string",
                    "default": "https://hf-mirror.com",
                },
                {
                    "key": "region_filter",
                    "label": "区域过滤",
                    "description": regional_catalogue_description(),
                    "type": "select",
                    "options": ["china", "auto", "global", "null"],
                    "default": "auto",
                },
                {
                    "key": "top_k",
                    "label": "Top-K 候选",
                    "description": "返回前 K 个候选物种",
                    "type": "int",
                    "default": 5,
                },
                {
                    "key": "alternatives_threshold",
                    "label": "备选阈值",
                    "description": "显示备选结果的置信度阈值",
                    "type": "int",
                    "default": 70,
                },
                {
                    "key": "low_confidence_threshold",
                    "label": "低置信度阈值",
                    "description": "标记为不确定的置信度阈值",
                    "type": "int",
                    "default": 60,
                },
            ],
            "web": [
                {
                    "key": "log_level",
                    "label": "日志级别",
                    "description": "info/debug",
                    "type": "select",
                    "options": ["info", "debug"],
                    "default": "info",
                },
            ],
        },
    }


def get_nested_value(obj, key_path):
    """Get value from nested dict using dot notation."""
    keys = key_path.split(".")
    value = obj
    for key in keys:
        if isinstance(value, dict):
            value = value.get(key)
        else:
            return None
    return value


def set_nested_value(obj, key_path, value):
    """Set value in nested dict using dot notation, supports array indices like sources[0].path."""
    keys = re.split(r"\.(?!\d)", key_path)
    current = obj

    for key in keys[:-1]:
        array_match = re.match(r"^(\w+)\[(\d+)\]$", key)
        if array_match:
            array_key = array_match.group(1)
            index = int(array_match.group(2))

            if array_key not in current:
                current[array_key] = []
            while len(current[array_key]) <= index:
                current[array_key].append({})
            current = current[array_key][index]
        else:
            if key not in current:
                current[key] = {}
            current = current[key]

    final_key = keys[-1]
    array_match = re.match(r"^(\w+)\[(\d+)\]$", final_key)
    if array_match:
        array_key = array_match.group(1)
        index = int(array_match.group(2))
        if array_key not in current:
            current[array_key] = []
        while len(current[array_key]) <= index:
            current[array_key].append({})
        current[array_key][index] = value
    else:
        current[final_key] = value
