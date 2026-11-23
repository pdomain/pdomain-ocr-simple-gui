"""One background job that downloads the OCR model files."""

from __future__ import annotations

import asyncio
import logging
import re
import sys
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import import_module
from inspect import Parameter, signature
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal, Protocol, cast

if TYPE_CHECKING:
    from collections.abc import Generator

from pdomain_book_tools.hf.models import (
    DEFAULT_DET_FILENAME,
    DEFAULT_HF_REPO,
    DEFAULT_RECO_FILENAME,
    OCR_MODEL_SIDECARS,
)

from pdomain_ocr_simple_gui.constants import APP_ID
from pdomain_ocr_simple_gui.model_catalog import LAYOUT_MODEL_FILES, LAYOUT_REPO, LAYOUT_REVISION

DownloadState = Literal["idle", "queued", "running", "succeeded", "failed"]
FileState = Literal["pending", "downloading", "cached", "failed"]
_DownloadSource = Literal["installer", "runtime"]
MODEL_DOWNLOAD_JOB_ID = "model-download"
_MODEL_FILES = (DEFAULT_DET_FILENAME, DEFAULT_RECO_FILENAME)
logger = logging.getLogger(__name__)


class _SnapshotResolver(Protocol):
    def snapshot_download(self, repo_id: str, *, cache_dir: str, ignore_patterns: str) -> str: ...


class _ModelComponents(Protocol):
    ModelCacheEntry: Callable[[Path, str, str, str], object]

    def track_model_download(
        self, app: str, source: str, entries: tuple[object, ...], download: Callable[[], None]
    ) -> None: ...


def _model_components() -> _ModelComponents | None:
    if sys.platform != "darwin":
        return None
    module = "pdomain_ops.suite.model_components"
    try:
        return cast("_ModelComponents", cast("object", import_module(module)))
    except ModuleNotFoundError as exc:
        if exc.name != module:
            raise
        return None


_ModelFileFetcher = Callable[[str, str, str | None], Path]


class _GuardedDownload(Protocol):
    def __call__(
        self,
        repo: str,
        filename: str,
        revision: str | None,
        *,
        sidecars: tuple[str, ...],
        file_fetcher: _ModelFileFetcher,
    ) -> Path: ...


def _guarded_fetcher(source: _DownloadSource) -> _ModelFileFetcher | None:
    components = _model_components()
    if components is None or not hasattr(import_module("pdomain_book_tools.hf"), "ModelFileFetcher"):
        return None
    from pdomain_book_tools.hf.download import hf_download

    parameter = signature(hf_download).parameters.get("file_fetcher")
    if parameter is None or parameter.kind not in (Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY):
        return None
    factory: object = getattr(components, "make_model_file_fetcher", None)
    if not callable(factory):
        return None
    return cast("Callable[[str, str], _ModelFileFetcher]", factory)(APP_ID, source)


def _download_model_file(
    repo: str,
    filename: str,
    revision: str | None,
    fetcher: _ModelFileFetcher | None,
    *,
    sidecars: tuple[str, ...] = (),
) -> Path:
    from pdomain_book_tools.hf.download import hf_download

    if fetcher is not None:
        return cast("_GuardedDownload", hf_download)(
            repo, filename, revision, sidecars=sidecars, file_fetcher=fetcher
        )
    if sidecars:
        return hf_download(repo, filename, revision, sidecars=sidecars)
    return hf_download(repo, filename, revision)


def _cached_model_revision(root: Path, filename: str, path: Path) -> str | None:
    try:
        revision, *parts = path.absolute().relative_to(root).parts
    except ValueError:
        return None
    if tuple(parts) != PurePosixPath(filename).parts or not re.fullmatch(r"[0-9a-f]{40}", revision):
        return None
    return revision


def _track_model_entries(
    source: _DownloadSource,
    download: Callable[[], None],
    *,
    revision: str | None,
    include_layout: bool = False,
) -> None:
    components = _model_components()
    if components is None:
        download()
        return
    from pdomain_ocr_simple_gui.routes.model_cache import get_model_cache_status

    status = get_model_cache_status()
    cache = Path(status.cache_root).absolute()
    root = cache / f"models--{DEFAULT_HF_REPO.replace('/', '--')}" / "snapshots"
    entries: list[object] = []
    for file in status.files:
        entry_revision = revision
        if entry_revision is None and file.cached and file.path is not None:
            entry_revision = _cached_model_revision(root, file.filename, Path(file.path))
        if entry_revision is None:
            continue
        filename = file.filename
        sidecars = tuple(str(PurePosixPath(filename).with_suffix(ext)) for ext in OCR_MODEL_SIDECARS)
        entries.extend(
            components.ModelCacheEntry(cache, DEFAULT_HF_REPO, entry_revision, name)
            for name in (filename, *sidecars)
        )
    if include_layout:
        entries.extend(
            components.ModelCacheEntry(cache, LAYOUT_REPO, LAYOUT_REVISION, name)
            for name in LAYOUT_MODEL_FILES
        )
    if entries:
        components.track_model_download(APP_ID, source, tuple(entries), download)
    else:
        download()


def _track_models(
    source: _DownloadSource,
    download: Callable[[], None],
    *,
    revision: str | None = None,
    include_layout: bool = False,
) -> None:
    started = finished = False

    def tracked_download() -> None:
        nonlocal started, finished
        started = True
        download()
        finished = True

    try:
        if include_layout:
            _track_model_entries(source, tracked_download, revision=revision, include_layout=True)
        else:
            _track_model_entries(source, tracked_download, revision=revision)
    except Exception:  # registry failures must not fail or repeat the actual download
        if started and not finished:
            raise
        logger.warning("Could not record OCR model claims", exc_info=True)
        if not started:
            download()


def claim_cached_models(*, source: _DownloadSource = "runtime", include_layout: bool = False) -> None:
    """Claim reusable snapshots already recorded in the shared Mac registry."""
    _track_models(source, lambda: None, include_layout=include_layout)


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


def _resolve_download_revision() -> str | None:
    if _model_components() is None:
        return None
    from pdomain_ocr_simple_gui.routes.model_cache import get_model_cache_status

    hub = cast("_SnapshotResolver", cast("object", import_module("huggingface_hub")))
    # Resolve and cache the Hub's branch ref without populating any model entries.
    cache_root = get_model_cache_status().cache_root
    snapshot_path = hub.snapshot_download(DEFAULT_HF_REPO, cache_dir=cache_root, ignore_patterns="*")
    revision = Path(snapshot_path).name
    if re.fullmatch(r"[0-9a-f]{40}", revision) is None:
        raise ValueError("Could not resolve an immutable revision for the OCR models.")
    return revision


def _download_files(
    on_finished: Callable[[], None] | None, source: _DownloadSource, include_layout: bool
) -> None:
    stop = threading.Event()
    try:
        threading.Thread(
            target=_watch_download_bytes, args=(stop,), name="ocr-model-progress", daemon=True
        ).start()

        from pdomain_ocr_simple_gui.routes.model_cache import get_layout_cache_files, get_model_cache_status

        cached = {
            file.filename: file.cached for file in get_model_cache_status(include_layout=include_layout).files
        }

        fetcher = _guarded_fetcher(source)

        def download() -> None:
            for filename in _MODEL_FILES:
                if cached.get(filename) and all(cached.get(name) for name in _MODEL_FILES):
                    _set_file_state(filename, "cached", None)
                    continue
                _set_file_state(filename, "downloading", f"Downloading {filename}")
                logger.info("Downloading %s from %s", filename, DEFAULT_HF_REPO)
                _ = _download_model_file(
                    DEFAULT_HF_REPO, filename, revision, fetcher, sidecars=OCR_MODEL_SIDECARS
                )
                _set_file_state(filename, "cached", f"Downloaded {filename}")
            if include_layout:
                for file in get_layout_cache_files():
                    if not file.cached:
                        _set_file_state(
                            file.filename, "downloading", f"Downloading page layout file {file.filename}"
                        )
                        _ = _download_model_file(LAYOUT_REPO, file.filename, LAYOUT_REVISION, fetcher)
                    _set_file_state(file.filename, "cached", None)

        with _follow_hub_progress():
            revision = (
                None if all(cached.get(name) for name in _MODEL_FILES) else _resolve_download_revision()
            )
            if fetcher is None:
                _track_models(source, download, revision=revision, include_layout=include_layout)
            else:
                download()
                _track_models(source, lambda: None, revision=revision, include_layout=include_layout)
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


def ensure_layout_models(*, source: _DownloadSource = "runtime") -> None:
    """Prepare the pinned layout files for an OCR engine that does not use DocTR."""
    from pdomain_ocr_simple_gui.routes.model_cache import get_layout_cache_files, get_model_cache_status

    files = get_layout_cache_files()
    fetcher = _guarded_fetcher(source)

    def download() -> None:
        for file in files:
            if not file.cached:
                _ = _download_model_file(LAYOUT_REPO, file.filename, LAYOUT_REVISION, fetcher)

    components = _model_components()
    if components is None:
        download()
        return
    cache = Path(get_model_cache_status().cache_root).absolute()
    entries = tuple(
        components.ModelCacheEntry(cache, LAYOUT_REPO, LAYOUT_REVISION, file.filename) for file in files
    )
    if fetcher is None:
        components.track_model_download(APP_ID, source, entries, download)
    else:
        download()
        components.track_model_download(APP_ID, source, entries, lambda: None)


async def prepare_ocr_dispatch(engine: str, dispatcher: object) -> str | None:
    """Prepare only the model groups used by the real local OCR worker."""
    from pdomain_ops.gpu import LocalStageDispatcher

    if not isinstance(dispatcher, LocalStageDispatcher):
        return None
    if engine == "doctr":
        return await asyncio.to_thread(ensure_doctr_model_revision)
    if engine == "tesseract":
        await asyncio.to_thread(ensure_layout_models)
    return None


def ensure_doctr_model_revision() -> str:
    """Return the exact ready snapshot, fetching it through the tracked job if needed."""
    from pdomain_ocr_simple_gui.routes.model_cache import get_model_cache_status

    job = wait_for_model_download(include_layout=True)
    if job.state != "succeeded":
        raise RuntimeError(job.error or "The OCR model download failed. Retry it in Settings → Models.")
    status = get_model_cache_status()
    root = Path(status.cache_root).absolute() / f"models--{DEFAULT_HF_REPO.replace('/', '--')}" / "snapshots"
    revisions = {
        _cached_model_revision(root, file.filename, Path(file.path)) if file.path is not None else None
        for file in status.files
    }
    revision = next(iter(revisions)) if len(revisions) == 1 else None
    if not status.cached or revision is None:
        raise RuntimeError("The DocTR checkpoints do not share a cached revision. Retry the model download.")
    return revision


def wait_for_model_download(
    on_finished: Callable[[], None] | None = None, *, include_layout: bool = False
) -> ModelDownloadJob:
    """Wait for the shared download worker from a synchronous caller."""
    job = ensure_model_download(on_finished, include_layout=include_layout)
    if job.state in {"queued", "running"}:
        with _lock:
            thread = _runtime.thread
        if thread is not None:
            thread.join()
        job = snapshot()
    if include_layout and job.state == "succeeded" and len(job.files) == len(_MODEL_FILES):
        # An earlier compatibility caller may have started a DocTR-only job.
        return wait_for_model_download(include_layout=True)
    return job


def ensure_model_download(
    on_finished: Callable[[], None] | None = None,
    *,
    source: _DownloadSource = "runtime",
    include_layout: bool = False,
) -> ModelDownloadJob:
    """Start the download job when the model files are not already cached.

    ``on_finished`` runs when this call does not start a worker, or when the
    worker finishes. The desktop route uses it to hold a lifecycle activity
    until the download is done.
    """
    from pdomain_ocr_simple_gui.routes.model_cache import get_model_cache_status

    started = False
    try:
        cached = get_model_cache_status(include_layout=include_layout)
        if cached.cached:
            claim_cached_models(source=source, include_layout=include_layout)
        with _lock:
            if _job.state in {"queued", "running"}:
                return _copy_job(_job)
            names = (*_MODEL_FILES, *LAYOUT_MODEL_FILES) if include_layout else _MODEL_FILES
            _job.files = [DownloadFileStatus(filename=name, state="pending") for name in names]
            if cached.cached:
                _job.state = "succeeded"
                _job.progress_message = "OCR models are ready."
                _job.error = None
                for item in _job.files:
                    item.state = "cached"
                return _copy_job(_job)

            thread = threading.Thread(
                target=_download_files,
                args=(on_finished, source, include_layout),
                name="ocr-model-download",
                daemon=False,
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
