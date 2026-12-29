"""Resolve page scans and reuse browser-ready images."""

from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import uuid4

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


def read_viewer_image(source: Path, content: bytes, fmt: ViewerImageFormat, project_id: str) -> bytes:
    """Return *content*, the bytes of the scan *source*, in a form the browser shows.

    A transcode is kept in the project folder under the hash of the scan, so a
    replaced scan never gets the transcode of the old one.
    """
    suffix = f".{fmt.lower()}"
    if source.suffix.lower() == suffix:
        return content

    # Not named after the scan: Windows paths are short.
    digest = hashlib.sha256(content).hexdigest()[:16]
    cached = get_project_dir(project_id) / f"{digest}.viewer{suffix}"
    if cached.exists():
        return cached.read_bytes()

    from PIL.Image import open as open_image  # an image decoder, not a text file

    encoded = BytesIO()
    with open_image(BytesIO(content)) as image:
        if fmt == "PNG":
            image.save(encoded, format="PNG")
        elif image.mode in ("RGB", "RGBA"):
            image.save(encoded, format="WEBP", quality=80)
        else:
            with image.convert("RGB") as converted:
                converted.save(encoded, format="WEBP", quality=80)
    partial = cached.with_name(f"{uuid4().hex[:12]}.partial")
    _ = partial.write_bytes(encoded.getvalue())
    _ = partial.replace(cached)
    return encoded.getvalue()
