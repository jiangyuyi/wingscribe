"""
鸟类识别模块

提供以下识别引擎：
- 本地 BioCLIP 模型 (`LocalBirdRecognizer`)
- 懂鸟 API (`DongniaoRecognizer`)
"""
from .inference_dongniao import DongniaoRecognizer
from .inference_local import LocalBirdRecognizer

__all__ = [
    "LocalBirdRecognizer",
    "DongniaoRecognizer",
]
