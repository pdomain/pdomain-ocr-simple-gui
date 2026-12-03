"""Resolve page scans and reuse browser-ready images."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pdomain_ocr_simple_gui.storage import get_project_dir

ViewerImageFormat = Literal["WEBP", "PNG"]


def resolve_page_image(source_path: str, page_name: str) -> Path:
    """Find the scan for a file or directory source."""
    source = Path(source_path)
    if source.is_file():
        if source.name != page_name:
            raise FileNotFoundError("Image file not found")
        image_path = source
    else:
        image_path = source / page_name
    if not image_path.exists():
        raise FileNotFoundError("Image file not found")
    return image_path


def prepare_viewer_image(source: Path, fmt: ViewerImageFormat, project_id: str) -> Path:
    """Return a browser-ready scan or its project-local transcode."""
    suffix = f".{fmt.lower()}"
    if source.suffix.lower() == suffix:
        return source

    cached = get_project_dir(project_id) / f"{source.name}.viewer{suffix}"
    if cached.exists() and cached.stat().st_mtime >= source.stat().st_mtime:
        return cached

    from PIL import Image

    with Image.open(source) as image:
        if fmt == "PNG":
            image.save(cached, format="PNG")
        elif image.mode in ("RGB", "RGBA"):
            image.save(cached, format="WEBP", quality=80)
        else:
            with image.convert("RGB") as converted:
                converted.save(cached, format="WEBP", quality=80)
    return cached
