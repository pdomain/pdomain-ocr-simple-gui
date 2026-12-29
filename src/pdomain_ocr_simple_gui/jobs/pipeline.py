"""OCR pipeline orchestration for pdomain-ocr-simple-gui.

Entry points:

* :func:`collect_images` — resolve a file or directory to a sorted list of
  image paths.
* :func:`run_project` — async driver that chunks pages into batches, dispatches
  OCR via ``LocalStageDispatcher.run_ocr_batch``, writes sidecars and ``.txt``
  files, and fires a status callback after each chunk.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypeAlias, cast

from pdomain_ops.gpu.types import OcrBatchRequest

from pdomain_ocr_simple_gui.jobs import job_status
from pdomain_ocr_simple_gui.jobs.layout_pass import LayoutSession, reorganize_ocr_page

logger = logging.getLogger("pdomain_ocr_simple_gui.pipeline")

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from pdomain_ocr_simple_gui.models import ProjectSpec, ProjectStatus


# Image extensions we recognise (case-insensitive).
_IMAGE_SUFFIXES: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".tiff",
        ".tif",
        # JPEG 2000 family — Pillow handles via OpenJPEG.
        ".jp2",
        ".j2k",
        ".jpf",
        ".jpx",
        ".jpm",
    }
)

NO_IMAGES_ERROR = (
    "No supported image files found in source; supported extensions are "
    + ", ".join(sorted(_IMAGE_SUFFIXES))
    + "."
)

# Default batch size when spec.batch_pages is None.
_DEFAULT_BATCH_PAGES: int = 8

# Default per-chunk dispatcher timeout in seconds (15 minutes).
_DEFAULT_BATCH_TIMEOUT_S: float = 900.0

JsonPrimitive: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonPrimitive | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject: TypeAlias = dict[str, JsonValue]


class OCRDispatcher(Protocol):
    """Structural type for OCR dispatchers used by this module.

    ``run_ocr_batch`` accepts ``OcrBatchRequest.device`` — populated from
    ``resolve_device(spec.device)`` where the request is built (see
    :func:`run_project`) — and consumed by
    ``pdomain_ops.gpu.LocalStageDispatcher.run_ocr_batch``.
    """

    async def run_ocr_batch(
        self,
        req: OcrBatchRequest,
    ) -> list[dict[str, object]]:
        """Run batched OCR on multiple pages.

        Accepts image bytes; returns one page dict per input image, in order.
        """
        ...


def resolve_device(choice: str) -> str | None:
    """Translate a job's device choice into a run_stage/run_ocr_batch override.

    - "auto" -> None (dispatcher auto-detects via pick_device)
    - "cpu"  -> "cpu"
    - "gpu"  -> the detected accelerator ("local"/"mps"); falls back to the
      detected device, which run_stage degrades to cpu when no GPU impl.

    The result is forwarded to both dispatch seams: :func:`run_project`
    passes it as ``OcrBatchRequest.device``, and ``routes.pages.rerun_page``
    passes it as ``run_stage(..., device=...)``.
    """
    if choice == "cpu":
        return "cpu"
    if choice == "gpu":
        try:
            from pdomain_ops.gpu.device import pick_device

            return pick_device()
        except (ImportError, ValueError, RuntimeError):
            return None
    return None


def batch_timeout_s() -> float | None:
    """Return the per-chunk dispatcher wait timeout in seconds, or ``None`` to disable it.

    Reads ``PDOMAIN_OCR_BATCH_TIMEOUT_S`` (float seconds, default
    :data:`_DEFAULT_BATCH_TIMEOUT_S`). A value ``<= 0`` disables the timeout
    (``asyncio.wait_for(..., timeout=None)`` waits indefinitely) — some
    deployments run engines whose per-chunk latency is unbounded by design
    and need to opt out. Shared by :func:`run_project` (batch dispatch) and
    ``routes.pages.rerun_page`` (single-page dispatch).
    """
    raw = os.environ.get("PDOMAIN_OCR_BATCH_TIMEOUT_S")
    timeout = float(raw) if raw else _DEFAULT_BATCH_TIMEOUT_S
    return timeout if timeout > 0 else None


def _json_object_or_none(value: object) -> JsonObject | None:
    """Return value as a JSON object when shape looks like dict[str, ...]."""
    if not isinstance(value, dict):
        return None
    raw_dict = cast("dict[object, object]", value)
    if not all(isinstance(key, str) for key in raw_dict):
        return None
    return cast("JsonObject", raw_dict)


def _json_object_list(value: object) -> list[JsonObject]:
    """Filter a JSON-like list down to dict members only."""
    if not isinstance(value, list):
        return []
    raw_list = cast("list[object]", value)
    objects: list[JsonObject] = []
    for item in raw_list:
        obj = _json_object_or_none(item)
        if obj is not None:
            objects.append(obj)
    return objects


def first_page_dict(metadata: Mapping[str, object]) -> JsonObject:
    """Extract the first page object from stage metadata."""
    pages_list = _json_object_list(metadata.get("pages"))
    return pages_list[0] if pages_list else {}


def _bbox_xywh_from_bounding_box(bb: object, page_size: tuple[int, int]) -> JsonObject | None:
    """Convert a pdomain-book-tools bounding_box dict to page fractions {x, y, w, h}.

    Source shape::

        {
            "top_left":     {"x": float, "y": float, "is_normalized": bool},
            "bottom_right": {"x": float, "y": float, "is_normalized": bool},
            "is_normalized": bool,
        }

    DocTR emits fractions and Tesseract emits pixels (``is_normalized`` false).
    A box without the flag is read as fractions. Returns ``None`` when the
    shape isn't recognisable, or for a pixel box on a page of unknown size.
    """
    obj = _json_object_or_none(bb)
    if obj is None:
        return None
    tl = _json_object_or_none(obj.get("top_left"))
    br = _json_object_or_none(obj.get("bottom_right"))
    if tl is None or br is None:
        return None
    tl_x = tl.get("x")
    tl_y = tl.get("y")
    br_x = br.get("x")
    br_y = br.get("y")
    if not (
        isinstance(tl_x, (int, float))
        and isinstance(tl_y, (int, float))
        and isinstance(br_x, (int, float))
        and isinstance(br_y, (int, float))
    ):
        return None
    scale_x, scale_y = 1, 1
    if obj.get("is_normalized") is False:
        scale_x, scale_y = page_size
        if scale_x <= 0 or scale_y <= 0:
            return None
    return {
        "x": float(tl_x) / scale_x,
        "y": float(tl_y) / scale_y,
        "w": (float(br_x) - float(tl_x)) / scale_x,
        "h": (float(br_y) - float(tl_y)) / scale_y,
    }


def extract_words(page_dict: JsonObject) -> list[JsonObject]:
    """Flatten a pdomain-book-tools ``Page.to_dict()`` tree to word records.

    Walks the recursive ``Page → Block → … → Word`` tree (where ``Word``
    nodes carry ``type == "Word"``, a ``text`` string, a ``bounding_box``
    dict and an ``ocr_confidence`` float) and returns a flat list of::

        {"text": str, "bbox": {"x": float, "y": float, "w": float, "h": float},
         "confidence": float}

    Coordinates are page-relative (0..1, top-left origin), matching what
    ``WordBboxOverlay`` and ``/api/pages/{id}/{idx}/words`` already expect.
    Words missing geometry are skipped — they can't be rendered as overlays.
    """
    results: list[JsonObject] = []
    page_size = _page_dimensions(page_dict)

    def _walk(node: JsonObject) -> None:
        node_type = node.get("type")
        if node_type == "Word":
            text_value = node.get("text")
            if not isinstance(text_value, str) or not text_value:
                return
            bbox = _bbox_xywh_from_bounding_box(node.get("bounding_box"), page_size)
            if bbox is None:
                return
            conf_value = node.get("ocr_confidence")
            confidence = float(conf_value) if isinstance(conf_value, (int, float)) else 0.0
            results.append({"text": text_value, "bbox": bbox, "confidence": confidence})
            return
        items_value = node.get("items")
        if not isinstance(items_value, list):
            return
        for item in items_value:
            child = _json_object_or_none(item)
            if child is not None:
                _walk(child)

    _walk(page_dict)
    return results


def _page_dimensions(page_dict: JsonObject) -> tuple[int, int]:
    """Return (width, height) from a page dict, defaulting to (0, 0)."""
    width_raw = page_dict.get("width")
    height_raw = page_dict.get("height")
    width = int(width_raw) if isinstance(width_raw, (int, float)) else 0
    height = int(height_raw) if isinstance(height_raw, (int, float)) else 0
    return width, height


def build_sidecar_payload(page_dict: JsonObject, text: str) -> JsonObject:
    """Wrap a raw ``Page.to_dict()`` with normalized top-level keys.

    Adds ``text``, ``width``, ``height``, and a flat ``words`` array so that
    consumers (``GET /api/pages/{id}/{idx}`` and ``/words``) don't need to
    re-walk the recursive tree.  The original tree is preserved under the
    same keys it shipped with — ``items``, ``bounding_box``, etc. — so a
    full sidecar is still self-describing.
    """
    width, height = _page_dimensions(page_dict)
    payload: JsonObject = dict(page_dict)
    payload["text"] = text
    if width:
        payload["width"] = width
    if height:
        payload["height"] = height
    payload["words"] = cast("JsonValue", extract_words(page_dict))
    return payload


def _is_viewer_cache(path: Path) -> bool:
    """Return whether *path* is a PNG viewer copy left in a source folder by an older version."""
    original = path.name.removesuffix(".viewer.png")
    return original != path.name and Path(original).suffix.lower() in _IMAGE_SUFFIXES


async def collect_images(source_path: str) -> list[Path]:
    """Return a sorted list of image paths from *source_path*.

    If *source_path* is a file and has an image extension, returns
    ``[Path(source_path)]``.  If it is a directory, returns all immediate
    children whose suffix (case-insensitive) is in ``_IMAGE_SUFFIXES``,
    except viewer caches, sorted by name.  Returns ``[]`` for missing paths.
    """
    p = Path(source_path)
    if not p.exists():
        return []
    if p.is_file():
        if p.suffix.lower() in _IMAGE_SUFFIXES:
            return [p]
        return []
    # Directory
    return sorted(
        child
        for child in p.iterdir()
        if child.suffix.lower() in _IMAGE_SUFFIXES and not _is_viewer_cache(child)
    )


def extract_text(page_dict: JsonObject) -> str:
    """Extract plain text from a ``Page.to_dict()`` dict.

    The dict is a recursive structure mirroring the ``Block``/``Word`` tree:

    * ``{"type": "Page", "items": [...]}``
    * ``{"type": "Block", "items": [...]}``
    * ``{"type": "Word", "text": "..."}``

    Blocks are separated by double newlines; words within a line (block
    ``child_type == "WORD"``) are joined with spaces; nested blocks are
    separated by single newlines.  This mirrors :meth:`Page.text` semantics.
    """
    node_type_value = page_dict.get("type")
    if node_type_value == "Word":
        text_value = page_dict.get("text")
        return text_value if isinstance(text_value, str) else ""

    items_value = page_dict.get("items")
    if not isinstance(items_value, list):
        return ""

    child_type_value = page_dict.get("child_type")
    child_type = child_type_value if isinstance(child_type_value, str) else None
    node_type = node_type_value if isinstance(node_type_value, str) else ""

    parts: list[str] = []
    for item in items_value:
        child = _json_object_or_none(item)
        if child is None:
            continue
        text = extract_text(child)
        if text:
            parts.append(text)
    if not parts:
        return ""
    if node_type == "Page":
        # Top-level page: double newline between blocks
        return "\n\n".join(parts)
    if child_type in ("WORD", "WORDS"):
        # Line-level block containing words: join with spaces.
        # "WORDS" is the canonical BlockChildType value; "WORD" was the
        # legacy DocTR shape accepted for back-compat.
        return " ".join(parts)
    # Block containing child blocks: single newline between them
    return "\n".join(parts)


async def process_ocr_page(
    raw_page: JsonObject,
    image_path: Path,
    *,
    spec: ProjectSpec,
    layout_session: LayoutSession,
) -> tuple[str, JsonObject]:
    """Return normalized OCR text and its sidecar payload."""
    page = raw_page
    text = extract_text(raw_page)
    try:
        reorganized_page, reorganized_text = await asyncio.to_thread(
            reorganize_ocr_page,
            cast("dict[str, object]", raw_page),
            image_path,
            emit_illustration_placeholders=spec.emit_illustration_placeholders,
            session=layout_session,
        )
    except Exception:
        logger.exception(
            "reorganize_page() failed; falling back to raw OCR",
            extra={"context": f"project_id={spec.project_id!r}, image={image_path.name!r}"},
        )
    else:
        if reorganized_text.strip():
            page = cast("JsonObject", reorganized_page)
            text = reorganized_text

    try:
        from pdomain_book_tools.ocr import apply_text_normalizations

        text = apply_text_normalizations(
            text,
            straight_quotes=spec.straight_quotes,
            em_dash_to_double_hyphen=spec.em_dash_to_double_hyphen,
        )
    except ImportError:
        logger.debug("apply_text_normalizations unavailable; skipping cleanup")

    return text, build_sidecar_payload(page, text)


async def run_project(
    spec: ProjectSpec,
    dispatcher: OCRDispatcher,
    status_callback: Callable[[ProjectStatus], Awaitable[None]],
    *,
    stop_requested: Callable[[], bool] | None = None,
    model_revision: str | None = None,
) -> None:
    """Orchestrate OCR for all pages in *spec.source_path*.

    Pages are grouped into chunks of ``spec.batch_pages`` (default
    :data:`_DEFAULT_BATCH_PAGES`).  For each chunk:

    1. Reads image bytes for each page in the chunk.
    2. Builds an :class:`~pdomain_ops.gpu.types.OcrBatchRequest` and calls
       ``dispatcher.run_ocr_batch(req)``.
    3. For each returned page dict, runs ``reorganize_page`` + text
       normalizations + sidecar/txt writes.
    4. On exception (non-OOM or any), marks only that chunk's pages as
       ``failed`` and continues to the next chunk — one bad chunk does
       not abort the whole job.
    5. Calls *status_callback* after each chunk.

    **Device note:** ``OcrBatchRequest.device`` is populated from
    ``resolve_device(spec.device)`` when the request is built below, and is
    consumed by ``LocalStageDispatcher.run_ocr_batch`` (VRAM sizing, OOM
    backoff, CPU fallback still happen inside the dispatcher, but the
    caller's device choice is honored as the starting point).

    The project must already be written to storage with a ``pages`` list
    matching the discovered images (page names = image filenames) before
    ``run_project`` is called.  Callers are responsible for seeding the
    initial project state.
    """
    from pdomain_ocr_simple_gui.models import PageResult
    from pdomain_ocr_simple_gui.storage import (
        read_project,
        restore_page_outputs,
        scan_stamp,
        write_combined_outputs,
        write_output_page_files,
        write_page_artifacts,
    )

    images = await collect_images(spec.source_path)
    total = len(images)
    layout_session = LayoutSession(spec.device)

    # Resolve batch size: honor spec.batch_pages when set; fall back to default.
    batch_size: int = (
        spec.batch_pages if spec.batch_pages is not None and spec.batch_pages >= 1 else _DEFAULT_BATCH_PAGES
    )

    job_status.start_batch(spec, total)

    warm_status = job_status.set_progress(spec, "Loading OCR engine")
    await status_callback(warm_status)

    # A rerun of a cancelled or interrupted job starts with the pages already read.
    _, seeded = read_project(spec.project_id)
    done = {page.page_name for page in seeded.pages if page.state == "succeeded"}
    unread = [idx for idx, image in enumerate(images) if image.name not in done]
    completed = total - len(unread)

    # Process pages in chunks
    chunk_start = 0
    stopped = False
    while chunk_start < len(unread):
        if stop_requested is not None and stop_requested():
            stopped = True
            break
        chunk_end = min(chunk_start + batch_size, len(unread))
        chunk_indices = unread[chunk_start:chunk_end]
        chunk_images = [images[i] for i in chunk_indices]

        # Mark chunk pages as running
        for idx, img_path in zip(chunk_indices, chunk_images, strict=True):
            job_status.update_page_result(
                spec,
                PageResult(page_idx=idx, page_name=img_path.name, state="running"),
                in_batch=True,
            )

        try:
            # Build OcrBatchRequest — bytes-based, not path-based.
            # Stat before reading: a scan replaced during the read is checked again.
            infos = [img_path.stat() for img_path in chunk_images]
            # OcrBatchRequest is imported from pdomain_ops.gpu.types (>= 0.4.0).
            image_bytes = [img_path.read_bytes() for img_path in chunk_images]
            stamps = [scan_stamp(info, data) for info, data in zip(infos, image_bytes, strict=True)]
            source_ids = [f"{spec.project_id}/{idx}" for idx in chunk_indices]
            req = OcrBatchRequest(
                images=image_bytes,
                source_identifiers=source_ids,
                engine=spec.engine,
                language=spec.language,
                device=resolve_device(spec.device),
                model_revision=model_revision,
            )

            # Bound the dispatcher wait so a hung engine fails the chunk
            # and releases the job's semaphore slot. The executor thread
            # can continue after the timeout. pdomain-ops serializes builds
            # for the same predictor cache key (ocr-container-meta#397).
            timeout_s = batch_timeout_s()
            try:
                page_dicts: list[dict[str, object]] = await asyncio.wait_for(
                    dispatcher.run_ocr_batch(req), timeout=timeout_s
                )
            except TimeoutError:
                logger.exception(
                    "OCR batch timed out after %.1fs (PDOMAIN_OCR_BATCH_TIMEOUT_S); marking chunk failed",
                    timeout_s,
                    extra={"context": f"chunk_start={chunk_start}, chunk_end={chunk_end}"},
                )
                raise

            # Post-process each page in the successful chunk
            for local_i, (idx, img_path) in enumerate(zip(chunk_indices, chunk_images, strict=True)):
                text, sidecar_payload = await process_ocr_page(
                    cast("JsonObject", page_dicts[local_i]),
                    img_path,
                    spec=spec,
                    layout_session=layout_session,
                )
                saved_sidecar, saved_text = write_page_artifacts(
                    spec, idx, sidecar_payload, text, preserve_edit=True, scan=stamps[local_i]
                )

                # Mirror per-page artifacts into spec.output_dir for download.
                # The sidecar .json is ALWAYS mirrored (no save_json knob) —
                # the bbox overlay needs it (B-HOME-011 cleanup).
                write_output_page_files(
                    spec,
                    idx,
                    img_path.name,
                    saved_text,
                    saved_sidecar,
                )

                job_status.update_page_result(
                    spec,
                    PageResult(
                        page_idx=idx,
                        page_name=img_path.name,
                        state="succeeded",
                        text_preview=text[:60],
                    ),
                    in_batch=True,
                )
                completed += 1

        except Exception as exc:  # chunk failure must not abort the job
            logger.exception(
                "OCR batch failed for chunk; recording failure and continuing",
                extra={"context": (f"chunk_start={chunk_start}, chunk_end={chunk_end}")},
            )
            # Mark all pages in the failed chunk as failed
            for idx, img_path in zip(chunk_indices, chunk_images, strict=True):
                job_status.update_page_result(
                    spec,
                    PageResult(
                        page_idx=idx,
                        page_name=img_path.name,
                        state="failed",
                        error=str(exc),
                    ),
                    in_batch=True,
                )
            completed += len(chunk_indices)

        # Fire progress callback after each chunk
        updated_status = job_status.set_progress(spec, f"Processed {completed}/{total} pages")
        await status_callback(updated_status)

        chunk_start = chunk_end

    # Surface a "Writing outputs" message while we finalize the combined-txt
    # mirror. combined.txt is always written now (B-HOME-011 cleanup).
    writing_status = job_status.set_progress(spec, "Writing outputs")
    await status_callback(writing_status)

    _, final_status = read_project(spec.project_id)
    # Publish outputs while the job can still transition to failed.
    restore_page_outputs(spec, final_status)
    write_combined_outputs(spec, final_status)
    job_status.finish_batch(spec, final_status, total, stopped=stopped)
