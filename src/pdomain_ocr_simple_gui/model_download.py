"""One background job that downloads the OCR model files."""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

from pdomain_book_tools.hf.models import (
    DEFAULT_DET_FILENAME,
    DEFAULT_HF_REPO,
    DEFAULT_RECO_FILENAME,
    OCR_MODEL_SIDECARS,
)

DownloadState = Literal["idle", "queued", "running", "succeeded", "failed"]
FileState = Literal["pending", "downloading", "cached", "failed"]
MODEL_DOWNLOAD_JOB_ID = "model-download"
_MODEL_FILES = (DEFAULT_DET_FILENAME, DEFAULT_RECO_FILENAME)
logger = logging.getLogger(__name__)


@dataclass
class DownloadFileStatus:
    """Status of one model file in the download job."""

    filename: str
    state: FileState


@dataclass
class ModelDownloadJob:
    """The single model-download job."""

    id: str
    name: str
    state: DownloadState
    progress_message: str | None
    error: str | None
    repo: str
    bytes_downloaded: int
    bytes_total: int | None
    files: list[DownloadFileStatus]


@dataclass
class _Runtime:
    """Mutable worker handle. A class avoids rebinding a module global."""

    thread: threading.Thread | None = None


_lock = threading.Lock()
_runtime = _Runtime()
_job = ModelDownloadJob(
    id=MODEL_DOWNLOAD_JOB_ID,
    name="Download OCR models",
    state="idle",
    progress_message=None,
    error=None,
    repo=DEFAULT_HF_REPO,
    bytes_downloaded=0,
    bytes_total=None,
    files=[DownloadFileStatus(filename=name, state="pending") for name in _MODEL_FILES],
)


def _copy_job(job: ModelDownloadJob) -> ModelDownloadJob:
    return ModelDownloadJob(
        id=job.id,
        name=job.name,
        state=job.state,
        progress_message=job.progress_message,
        error=job.error,
        repo=job.repo,
        bytes_downloaded=job.bytes_downloaded,
        bytes_total=job.bytes_total,
        files=[DownloadFileStatus(filename=item.filename, state=item.state) for item in job.files],
    )


def snapshot() -> ModelDownloadJob:
    """Return a copy of the current download job."""
    with _lock:
        return _copy_job(_job)


def reset_model_download_state() -> None:
    """Stop tracking the download job. Tests use this between cases."""
    with _lock:
        thread = _runtime.thread
        _runtime.thread = None
    if thread is not None:
        thread.join(timeout=2)
    with _lock:
        _job.state = "idle"
        _job.progress_message = None
        _job.error = None
        _job.bytes_downloaded = 0
        _job.bytes_total = None
        for item in _job.files:
            item.state = "pending"


def format_download_progress(filename: str, amount: int) -> str:
    """Describe one file download, including how much has arrived."""
    if amount < 1000:
        return f"Downloading {filename}"
    if amount < 1_000_000:
        return f"Downloading {filename} — {amount // 1000} KB"
    whole = amount / 1_000_000
    if whole >= 10:
        return f"Downloading {filename} — {whole:.0f} MB"
    return f"Downloading {filename} — {whole:.1f} MB"


def _downloading_filename() -> str | None:
    """Return the active download. Caller holds ``_lock``."""
    if _job.state != "running":
        return None
    return next((item.filename for item in _job.files if item.state == "downloading"), None)


def note_download_bytes(amount: int, total: int | None = None) -> None:
    """Record byte progress for the file that is downloading now."""
    shown = 0 if amount < 0 else amount
    with _lock:
        current = _downloading_filename()
        if current is None:
            return
        _job.bytes_downloaded = shown
        if total is not None and total > 0:
            _job.bytes_total = total
        _job.progress_message = format_download_progress(current, shown)


@contextmanager
def _follow_hub_progress() -> Generator[None, None, None]:
    """Copy Hugging Face's own progress reports into the download job.

    The file on disk can stay unchanged until a large chunk is flushed, or
    until an optimized download writes the finished file. The hub still
    reports bytes as they arrive. A disabled bar returns before adding those
    bytes, which is the usual case for this app, so the increment is counted
    here. Small sidecar files are ignored so they do not replace the
    checkpoint's progress.
    """
    from weakref import WeakKeyDictionary

    from huggingface_hub.utils.tqdm import tqdm as hub_tqdm

    original = hub_tqdm.update
    last_at = 0.0
    # A disabled bar returns before adding ``n``. Keep the sum on the bar
    # object so a later bar cannot inherit it.
    counted: WeakKeyDictionary[hub_tqdm, float] = WeakKeyDictionary()

    def update(self: hub_tqdm, n: int | float | None = 1) -> bool | None:
        nonlocal last_at
        disabled = bool(getattr(self, "disable", False))
        result = original(self, n)
        total = getattr(self, "total", None)
        if disabled:
            delta = 1.0 if n is None else float(n)
            previous = counted.get(self)
            if previous is None:
                initial = getattr(self, "n", 0)
                previous = float(initial) if isinstance(initial, int | float) else 0.0
            current = previous + delta
            counted[self] = current
        else:
            raw = getattr(self, "n", None)
            if not isinstance(raw, int | float):
                return result
            current = float(raw)
        if isinstance(total, int | float) and 0 < total < 1_000_000:
            return result
        now = time.monotonic()
        finished = isinstance(total, int | float) and current >= total
        if not finished and now - last_at < 0.1:
            return result
        last_at = now
        total_bytes = int(total) if isinstance(total, int | float) and total > 0 else None
        note_download_bytes(int(current), total_bytes)
        return result

    hub_tqdm.update = update
    try:
        yield
    finally:
        hub_tqdm.update = original


def _watch_download_bytes(stop: threading.Event) -> None:
    from pdomain_ocr_simple_gui.routes.model_cache import incomplete_download_bytes

    while not stop.wait(0.2):
        with _lock:
            current = _downloading_filename()
        if current is None:
            continue
        try:
            amount = incomplete_download_bytes()
        except OSError:
            continue
        shown = 0 if amount < 0 else amount
        with _lock:
            if stop.is_set() or _downloading_filename() != current:
                continue
            if shown < _job.bytes_downloaded:
                continue
            _job.bytes_downloaded = shown
            _job.progress_message = format_download_progress(current, shown)


def _set_file_state(filename: str, state: FileState, message: str | None) -> None:
    with _lock:
        _job.state = "running"
        _job.progress_message = message
        if state == "downloading":
            _job.bytes_downloaded = 0
            _job.bytes_total = None
        for item in _job.files:
            if item.filename == filename:
                item.state = state


def _finish(state: DownloadState, message: str | None, error: str | None) -> None:
    with _lock:
        _job.state = state
        _job.progress_message = message
        _job.error = error
        if state != "running":
            _job.bytes_downloaded = 0
            _job.bytes_total = None


def _download_files(on_finished: Callable[[], None] | None) -> None:
    stop = threading.Event()
    try:
        from pdomain_book_tools.hf.download import hf_download

        threading.Thread(
            target=_watch_download_bytes, args=(stop,), name="ocr-model-progress", daemon=True
        ).start()
        with _follow_hub_progress():
            for filename in _MODEL_FILES:
                _set_file_state(filename, "downloading", f"Downloading {filename}")
                logger.info("Downloading %s from %s", filename, DEFAULT_HF_REPO)
                _ = hf_download(DEFAULT_HF_REPO, filename, None, sidecars=OCR_MODEL_SIDECARS)
                _set_file_state(filename, "cached", f"Downloaded {filename}")
    except Exception as exc:  # any download failure is the job error
        logger.exception("OCR model download failed")
        with _lock:
            for item in _job.files:
                if item.state == "downloading":
                    item.state = "failed"
        stop.set()
        _finish("failed", "The OCR model download failed.", str(exc))
    else:
        stop.set()
        _finish("succeeded", "OCR models are ready.", None)
    finally:
        stop.set()
        if on_finished is not None:
            on_finished()


def ensure_model_download(on_finished: Callable[[], None] | None = None) -> ModelDownloadJob:
    """Start the download job when the model files are not already cached.

    ``on_finished`` runs when this call does not start a worker, or when the
    worker finishes. The desktop route uses it to hold a lifecycle activity
    until the download is done.
    """
    from pdomain_ocr_simple_gui.routes.model_cache import get_model_cache_status

    started = False
    try:
        cached = get_model_cache_status()
        with _lock:
            if _job.state in {"queued", "running"}:
                return _copy_job(_job)
            if cached.cached:
                _job.state = "succeeded"
                _job.progress_message = "OCR models are ready."
                _job.error = None
                for item in _job.files:
                    item.state = "cached"
                return _copy_job(_job)

            thread = threading.Thread(
                target=_download_files, args=(on_finished,), name="ocr-model-download", daemon=False
            )
            thread.start()
            started = True
            _runtime.thread = thread
            _job.state = "queued"
            _job.progress_message = "Waiting to download the OCR models."
            _job.error = None
            for item in _job.files:
                item.state = "pending"
            return _copy_job(_job)
    finally:
        if not started and on_finished is not None:
            on_finished()
