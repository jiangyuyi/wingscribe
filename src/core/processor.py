from PIL import Image, ImageOps
import logging
from pathlib import Path
from typing import List, Tuple

class ImageProcessor:
    @staticmethod
    def crop_and_resize(
        image_path: str, 
        box: List[float], 
        output_path: str, 
        target_size: int = 640, 
        padding: int = 10,
        exif_transpose: bool = False,
    ) -> bool:
        """
        Crop the image based on the bounding box and resize it to target_size.
        Box format: [x1, y1, x2, y2]
        """
        try:
            with Image.open(image_path) as img:
                if exif_transpose:
                    img = ImageOps.exif_transpose(img)
                width, height = img.size
                x1, y1, x2, y2 = box
                
                # Apply padding
                x1 = max(0, x1 - padding)
                y1 = max(0, y1 - padding)
                x2 = min(width, x2 + padding)
                y2 = min(height, y2 + padding)
                
                # Crop
                cropped = img.crop((x1, y1, x2, y2))
                
                # Resize (maintain aspect ratio and pad if necessary, or just resize to square?)
                # Documentation says "缩放到目标尺寸（默认 640px）以供归档"
                # We'll use thumbnail/resize while maintaining aspect ratio or force square
                # BioCLIP usually expects 224x224, but YOLO/archiving might want larger.
                # Let's resize so the long edge is target_size.
                
                cropped.thumbnail((target_size, target_size), Image.Resampling.LANCZOS)
                
                # Create directory if it doesn't exist
                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                
                cropped.save(output_path, quality=95)
                return True
        except Exception as e:
            logging.error(f"Failed to process image {image_path}: {e}")
            return False

    @staticmethod
    def crop_center_region(
        image_path: str,
        output_path: str,
        ratio: float = 0.6,
        target_size: int = 640,
        exif_transpose: bool = True,
    ) -> bool:
        """Crop the centered `ratio` region of an image as a reference hint crop."""
        try:
            ratio_clamped = max(0.1, min(1.0, float(ratio)))
            with Image.open(image_path) as img:
                if exif_transpose:
                    img = ImageOps.exif_transpose(img)
                width, height = img.size
                if width <= 0 or height <= 0:
                    return False
                crop_w = max(1.0, width * ratio_clamped)
                crop_h = max(1.0, height * ratio_clamped)
                x1 = max(0, int(round((width - crop_w) / 2.0)))
                y1 = max(0, int(round((height - crop_h) / 2.0)))
                x2 = min(width, max(x1 + 1, int(round((width + crop_w) / 2.0))))
                y2 = min(height, max(y1 + 1, int(round((height + crop_h) / 2.0))))

                cropped = img.crop((x1, y1, x2, y2))
                if cropped.mode not in ("RGB", "L"):
                    cropped = cropped.convert("RGB")
                cropped.thumbnail((target_size, target_size), Image.Resampling.LANCZOS)
                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                cropped.save(output_path, quality=95)
                return True
        except Exception as e:
            logging.error(f"Failed to crop center region for {image_path}: {e}")
            return False
