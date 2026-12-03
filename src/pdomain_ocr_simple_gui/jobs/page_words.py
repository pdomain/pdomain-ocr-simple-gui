"""Read current and legacy OCR sidecars for word overlays."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pdomain_ocr_simple_gui.storage import read_page_sidecar, read_project, validate_project_id

if TYPE_CHECKING:
    from pdomain_ocr_simple_gui.storage import JSONObject, JSONValue

_Numeric = float | int


def _read_flat_words(page_dict: JSONObject) -> list[dict[str, object]] | None:
    """Return normalized overlay records, or None when the flat array is unusable."""
    raw = page_dict.get("words")
    if not isinstance(raw, list):
        return None
    out: list[dict[str, object]] = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        text = item.get("text")
        bbox = item.get("bbox")
        conf = item.get("confidence")
        if not isinstance(text, str) or not isinstance(bbox, dict):
            return None
        bx = bbox.get("x")
        by = bbox.get("y")
        bw = bbox.get("w")
        bh = bbox.get("h")
        if not (
            isinstance(bx, (int, float))
            and isinstance(by, (int, float))
            and isinstance(bw, (int, float))
            and isinstance(bh, (int, float))
        ):
            return None
        confidence = float(conf) if isinstance(conf, (int, float)) else 0.0
        out.append(
            {
                "text": text,
                "bbox": {
                    "x": float(bx),
                    "y": float(by),
                    "w": float(bw),
                    "h": float(bh),
                },
                "confidence": confidence,
            }
        )
    return out


def _read_legacy_words(page_dict: JSONObject) -> list[dict[str, object]]:
    """Read overlays from a legacy DocTR export."""
    results: list[dict[str, object]] = []
    blocks_raw = page_dict.get("blocks")
    if not isinstance(blocks_raw, list):
        return results
    for block in blocks_raw:
        if not isinstance(block, dict):
            continue
        lines_raw = block.get("lines")
        if not isinstance(lines_raw, list):
            continue
        for line in lines_raw:
            if not isinstance(line, dict):
                continue
            words_raw = line.get("words")
            if not isinstance(words_raw, list):
                continue
            for word in words_raw:
                overlay = _read_legacy_word(word)
                if overlay is not None:
                    results.append(overlay)
    return results


def _read_legacy_word(word: JSONValue) -> dict[str, object] | None:
    if not isinstance(word, dict):
        return None
    value = word.get("value")
    confidence = word.get("confidence")
    geometry = word.get("geometry")
    if not isinstance(value, str) or not isinstance(confidence, _Numeric):
        return None
    if not isinstance(geometry, list) or len(geometry) != 2:
        return None
    top_left, bottom_right = geometry
    if (
        not isinstance(top_left, list)
        or not isinstance(bottom_right, list)
        or len(top_left) != 2
        or len(bottom_right) != 2
    ):
        return None
    x, y = top_left
    right, bottom = bottom_right
    if not (
        isinstance(x, _Numeric)
        and isinstance(y, _Numeric)
        and isinstance(right, _Numeric)
        and isinstance(bottom, _Numeric)
    ):
        return None
    return {
        "text": value,
        "bbox": {"x": float(x), "y": float(y), "w": float(right) - float(x), "h": float(bottom) - float(y)},
        "confidence": float(confidence),
    }


def load_page_words(job_id: str, idx: int) -> list[dict[str, object]] | None:
    """Read overlays, returning None when the project or sidecar is missing."""
    validate_project_id(job_id)
    try:
        spec, _ = read_project(job_id)
        sidecar = read_page_sidecar(spec, idx)
    except FileNotFoundError:
        return None
    # Prefer the normalized flat ``words`` baked into the sidecar by the
    # pipeline; fall back to the DocTR-shaped walker for older sidecars
    # written before the build_sidecar_payload helper landed.
    prebaked = _read_flat_words(sidecar)
    if prebaked is not None:
        return prebaked
    return _read_legacy_words(sidecar)
