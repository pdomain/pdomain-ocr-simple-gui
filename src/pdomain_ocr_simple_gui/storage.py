"""Project storage helpers — sidecar IO, project dir management."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import locale
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import TypeAlias, cast
from uuid import uuid4

from pdomain_ocr_simple_gui.models import ProjectSpec, ProjectStatus
from pdomain_ocr_simple_gui.pathsafety import is_strictly_within

logger = logging.getLogger(__name__)

_PROJECTS_ROOT_DEFAULT: Path = Path.home() / ".local" / "share" / "pdomain-suite" / "simple-gui" / "projects"

_APP_ID = "pdomain-ocr-simple-gui"


def _jobs_location_pref() -> str:
    """Return the saved ``jobs_location`` pref, or "" when unset/unavailable.

    Reads through the same prefs adapter the ``/api/prefs`` route uses.  Lazily
    imports ``get_prefs_adapter`` to avoid an import cycle (app → routes →
    storage).  Any failure (no adapter, malformed prefs) degrades to "" so
    resolution falls back to the shipped default.
    """
    try:
        from pdomain_ocr_simple_gui.app import get_prefs_adapter

        adapter = get_prefs_adapter()
        if adapter is None:
            return ""
        app_data: dict[str, object] = cast("dict[str, object]", adapter.read().apps.get(_APP_ID, {}))
        jobs_loc: object = app_data.get("jobs_location", "")
        return jobs_loc if isinstance(jobs_loc, str) else ""
    except Exception:  # prefs are optional — never break storage resolution
        logger.exception(
            "Failed to read jobs_location pref; using env/default",
            extra={"context": "_jobs_location_pref()"},
        )
        return ""


def _projects_root() -> Path:
    """Return the projects root directory.

    Resolution precedence, evaluated per call so a saved pref applies
    immediately (no restart):

    1. ``PD_OCR_SIMPLE_GUI_PROJECTS_ROOT`` env var — wins when set. This keeps
       the test suite / CI isolation guard authoritative.
    2. The ``jobs_location`` app pref — when non-empty, expanded (``~``) and
       resolved to an absolute path.
    3. The shipped default under the user data dir.
    """
    from pdomain_ocr_simple_gui.locations import get_locations

    return get_locations(legacy_jobs_location=_jobs_location_pref()).projects_root


def get_projects_root() -> Path:
    """Return the projects root directory (public alias for cross-module use)."""
    return _projects_root()


JSONValue: TypeAlias = str | int | float | bool | list["JSONValue"] | dict[str, "JSONValue"] | None
JSONObject: TypeAlias = dict[str, JSONValue]


def _open_staged(path: Path) -> tuple[int, Path]:
    """Create a staging file beside *path*, open for writing.

    Not ``tempfile.mkstemp``: that hardcodes 0600 and ignores the umask, which
    is right for a private scratch file and wrong for one about to be
    published, because a rename preserves the mode. Passing the mode to
    ``os.open`` lets the kernel apply the umask exactly as for a plain
    ``open()``, so there is no chmod to forget and no umask to read. 0666, not
    0777: nothing published this way is a program.

    ``O_EXCL`` keeps ``mkstemp``'s guarantee that creation fails rather than
    opening an existing file or following a symlink into one.
    """
    while True:
        staged = path.parent / f".{path.name}.{uuid4().hex}.tmp"
        try:
            return os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666), staged
        except FileExistsError:  # pragma: no cover - needs a uuid4 collision
            continue


def write_text_atomic(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Write *text* to *path* atomically: same-dir tmp file + ``os.replace``.

    ``Path.write_text`` truncates the target before writing, so a concurrent
    reader (another worker, an API GET, or an external process such as the e2e
    test suite) can observe an empty or partial file mid-write. Publishing via
    ``os.replace`` is atomic on POSIX — readers only ever see the complete
    previous content or the complete new content. The tmp file lives in the
    target's directory so the rename never crosses a filesystem boundary; it
    is removed if anything fails before the replace lands.
    """
    fd, staged = _open_staged(path)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as fh:
            _ = fh.write(text)
        _ = staged.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            staged.unlink()
        raise


def read_text_file(path: Path) -> str:
    """Read a text file as UTF-8, or else in the system's encoding.

    Versions up to v0.5.7 wrote page text in the system's encoding, which on
    Windows is usually not UTF-8.
    """
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding=locale.getencoding())


def _read_json_object(path: Path) -> JSONObject:
    """Read a JSON file and ensure it contains an object with string keys."""
    data = cast("object", json.loads(read_text_file(path)))
    if not isinstance(data, dict):
        raise TypeError(f"Expected JSON object in {path}")
    return cast("JSONObject", data)


# Allowlist: only alphanumeric, hyphens, and underscores.
# UUIDs (the canonical project_id form) use hex digits and hyphens; this is intentionally
# narrow — forward slashes, dots, backslashes, null bytes, and percent signs are all banned.
_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_project_id(project_id: str) -> None:
    """Raise ValueError if project_id contains traversal-unsafe characters.

    Two defences in depth:
    1. Allowlist check — only [A-Za-z0-9_-] permitted; bans dots, slashes,
       backslashes, null bytes, percent signs, etc.
    2. Path containment — the resolved path must be a direct child of
       _projects_root() (not _projects_root() itself, not above it).

    Call this at the API boundary, before any filesystem operation.
    """
    if not _PROJECT_ID_RE.fullmatch(project_id):
        raise ValueError(
            f"Invalid project_id {project_id!r}: only A-Za-z0-9, hyphens and underscores allowed"
        )
    # Containment check against the resolved root (handles symlinks on the root)
    _root = _projects_root()
    resolved_root = _root.resolve()
    candidate = (_root / project_id).resolve()
    # Must be strictly under the root, not equal to it
    if not is_strictly_within(candidate, resolved_root):
        raise ValueError(f"project_id {project_id!r} resolves outside the project store")


def get_project_dir(project_id: str) -> Path:
    """Return the project directory for the given project_id."""
    return _projects_root() / project_id


def write_project(spec: ProjectSpec, status: ProjectStatus) -> None:
    """Write project.json to the project directory.

    The stored ``run_lock`` mark says that a version that locks its jobs wrote it.
    """
    proj_dir = get_project_dir(spec.project_id)
    proj_dir.mkdir(parents=True, exist_ok=True)
    data: JSONObject = {
        "spec": json.loads(spec.model_dump_json()),
        "status": json.loads(status.model_copy(update={"run_lock": True}).model_dump_json()),
    }
    # Atomic publish: the pipeline rewrites project.json on every status/page
    # transition while readers (API GETs, the e2e test process) read it from
    # disk concurrently — a truncate-in-place write_text races to an empty read.
    write_text_atomic(proj_dir / "project.json", json.dumps(data, indent=2))


def read_project(project_id: str) -> tuple[ProjectSpec, ProjectStatus]:
    """Read spec and status from project.json; raises FileNotFoundError if missing."""
    proj_file = get_project_dir(project_id) / "project.json"
    if not proj_file.exists():
        raise FileNotFoundError(f"Project not found: {project_id}")
    data = _read_json_object(proj_file)
    spec = ProjectSpec.model_validate(data["spec"])
    status = ProjectStatus.model_validate(data["status"])
    return spec, status


def _page_name_for_idx(spec: ProjectSpec, status: ProjectStatus, idx: int) -> str:
    """Return the page_name for a given index from the status pages list."""
    for page in status.pages:
        if page.page_idx == idx:
            return page.page_name
    raise FileNotFoundError(f"Page index {idx} not found in project {spec.project_id}")


def _pages_dir(spec: ProjectSpec) -> Path:
    return get_project_dir(spec.project_id) / "pages"


def write_page_sidecar(spec: ProjectSpec, idx: int, page_dict: JSONObject) -> None:
    """Write a per-page JSON sidecar. Reads status to resolve page_name."""
    _, status = read_project(spec.project_id)
    page_name = _page_name_for_idx(spec, status, idx)
    pages_dir = _pages_dir(spec)
    pages_dir.mkdir(parents=True, exist_ok=True)
    write_text_atomic(pages_dir / f"{page_name}.json", json.dumps(page_dict, indent=2))


def read_page_sidecar(spec: ProjectSpec, idx: int) -> JSONObject:
    """Read a per-page JSON sidecar; raises FileNotFoundError if missing."""
    _, status = read_project(spec.project_id)
    page_name = _page_name_for_idx(spec, status, idx)
    sidecar_path = _pages_dir(spec) / f"{page_name}.json"
    if not sidecar_path.exists():
        raise FileNotFoundError(f"Sidecar not found for page {idx} in {spec.project_id}")
    return _read_json_object(sidecar_path)


def write_txt(spec: ProjectSpec, idx: int, text: str) -> None:
    """Write plain-text OCR output for one page."""
    _, status = read_project(spec.project_id)
    page_name = _page_name_for_idx(spec, status, idx)
    pages_dir = _pages_dir(spec)
    pages_dir.mkdir(parents=True, exist_ok=True)
    _ = (pages_dir / f"{page_name}.txt").write_text(text, encoding="utf-8")


# Sidecar key that records which scan the page was read from.
_SCAN_KEY = "source_image"
# Sidecar key that names the file holding the edit of a replaced scan.
REPLACED_EDIT_KEY = "replaced_edit"
# Sidecar key with the scan that a saved edit was made on. It is not _SCAN_KEY:
# saving text on an unread page must not make a resumed job take it as read.
EDIT_SCAN_KEY = "edit_scan"
# Sidecar key that asks the person to check an edit with no record of its scan.
UNVERIFIED_EDIT_KEY = "unverified_edit"


def scan_stamp(info: os.stat_result, content: bytes) -> JSONObject:
    """Return the record of a scan. Take *info* before reading *content*."""
    return {
        "size": info.st_size,
        "mtime_ns": info.st_mtime_ns,
        "sha256": hashlib.sha256(content).hexdigest(),
    }


@functools.lru_cache(maxsize=4096)
def _file_sha256(path: Path, size: int, mtime_ns: int) -> str:
    del size, mtime_ns  # they only tell one version of the file from another
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def scan_sha256(image: Path) -> str:
    """Return the hash of a scan, remembered for its path, size and time."""
    info = image.stat()
    return _file_sha256(image, info.st_size, info.st_mtime_ns)


def _same_size_and_time(recorded: JSONValue, size: JSONValue, mtime_ns: JSONValue) -> bool:
    return isinstance(recorded, dict) and (recorded.get("size"), recorded.get("mtime_ns")) == (size, mtime_ns)


def _read_sidecar_or_none(path: Path) -> JSONObject | None:
    """Return the sidecar, or None when it is missing or damaged."""
    try:
        return _read_json_object(path)
    except FileNotFoundError:
        return None
    except (TypeError, ValueError):  # ValueError covers bad JSON and bad encoding
        logger.exception("Damaged page file %s", path)
        return None


def _read_text_or_none(path: Path) -> str | None:
    """Return the text of a file, or None when it is missing or cannot be decoded."""
    try:
        return read_text_file(path)
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        logger.exception("Damaged page file %s", path)
        return None


def _page_text(pages_dir: Path, page_name: str) -> str | None:
    """Return the text of a page from its JSON, or else from its text file.

    The JSON is plain ASCII. A text file saved in the system's encoding can also
    be valid UTF-8, and would then be misread.
    """
    sidecar_path = pages_dir / f"{page_name}.json"
    sidecar = _read_sidecar_or_none(sidecar_path) if sidecar_path.exists() else None
    if sidecar is not None:
        for key in ("edited_text", "text"):
            if isinstance(text := sidecar.get(key), str):
                return text
    return _read_text_or_none(pages_dir / f"{page_name}.txt")


def _scan_replaced(sidecar_path: Path, sidecar: JSONObject, stamp: JSONObject) -> bool:
    """Return whether the saved page was read from another scan than *stamp*.

    A page saved without a record counts as replaced only when the scan changed
    after the page was last written.
    """
    recorded = sidecar.get(_SCAN_KEY)
    if isinstance(recorded, dict):
        if "sha256" in recorded:
            return recorded["sha256"] != stamp["sha256"]
        return not _same_size_and_time(recorded, stamp["size"], stamp["mtime_ns"])
    changed = stamp["mtime_ns"]
    return isinstance(changed, int) and changed > sidecar_path.stat().st_mtime_ns


def _edit_is_stale(sidecar_path: Path, saved: JSONObject, scan: JSONObject) -> bool:
    """Return whether a saved edit belongs to another scan than *scan*.

    An edit saved by v0.5.7 has no record of its scan, so the page's own record
    decides, or the file times.
    """
    made_on = saved.get(EDIT_SCAN_KEY)
    if isinstance(made_on, dict):
        return made_on.get("sha256") != scan["sha256"]
    return _scan_replaced(sidecar_path, saved, scan)


def edit_is_of_another_scan(sidecar: JSONObject, sha256: str | None) -> bool:
    """Return whether the saved edit is recorded against another scan than *sha256*.

    False when either is unknown.
    """
    made_on = sidecar.get(EDIT_SCAN_KEY)
    return sha256 is not None and isinstance(made_on, dict) and made_on.get("sha256") != sha256


def confirm_page_scan(spec: ProjectSpec, image: Path) -> bool:
    """Return whether the saved result of a page was read from the scan *image* holds now.

    The content is compared when the size or time differ, and the record is then
    brought up to date. A page without a record is not confirmed, so that it is
    read again.
    """
    pages_dir = _pages_dir(spec)
    sidecar_path = pages_dir / f"{image.name}.json"
    if _read_text_or_none(pages_dir / f"{image.name}.txt") is None:
        return False
    sidecar = _read_sidecar_or_none(sidecar_path)
    if sidecar is None or not isinstance(recorded := sidecar.get(_SCAN_KEY), dict):
        return False
    info = image.stat()
    # Enough to skip a finished page without hashing every scan. A page that is
    # read again compares the hashes alone, in _scan_replaced.
    if _same_size_and_time(recorded, info.st_size, info.st_mtime_ns):
        return True
    if recorded.get("size") != info.st_size:
        return False
    stamp = scan_stamp(info, image.read_bytes())
    if recorded.get("sha256") != stamp["sha256"]:
        return False
    write_text_atomic(sidecar_path, json.dumps({**sidecar, _SCAN_KEY: stamp}, indent=2))
    return True


def _free_path(folder: Path, stem: str, suffix: str) -> Path:
    """Return ``<stem><suffix>`` in *folder*, numbered when that name is taken."""
    path = folder / f"{stem}{suffix}"
    number = 1
    while path.exists():
        number += 1
        path = folder / f"{stem}-{number}{suffix}"
    return path


def _keep_damaged_copy(pages_dir: Path, *names: str) -> None:
    """Copy damaged page files before new ones replace them."""
    for name in names:
        source = pages_dir / name
        if source.is_file():
            kept = _free_path(pages_dir, name, ".damaged")
            _ = shutil.copy2(source, kept)
            logger.warning("Kept a copy of %s as %s", source, kept)


def _set_edit_aside(spec: ProjectSpec, page_name: str, edit: str) -> str:
    """Keep the edit of a replaced scan in the job folder and the output folder.

    Return the name of the file in the output folder, or else in the job folder.
    """
    targets = [(_pages_dir(spec), page_name)]
    out = _output_dir(spec)
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        targets.append((out, Path(page_name).stem or page_name))
    kept = Path()
    for folder, stem in targets:
        kept = _free_path(folder, f"{stem}.old-scan-edit", ".txt")
        write_text_atomic(kept, edit)
        logger.warning("The scan %s was replaced; its saved edit is now in %s", page_name, kept)
    return kept.name


def write_page_artifacts(
    spec: ProjectSpec,
    idx: int,
    sidecar: JSONObject,
    text: str,
    *,
    preserve_edit: bool = False,
    scan: JSONObject | None = None,
) -> tuple[JSONObject, str]:
    """Write the canonical JSON and text for one page, and return what was written.

    With *preserve_edit*, an edit that the user saved earlier replaces *text*.
    *scan* is the stamp of the image that was read. An edit of another image is
    set aside in its own file instead. A damaged page file holds no edit, and a
    copy of it is kept.
    """
    _, status = read_project(spec.project_id)
    page_name = _page_name_for_idx(spec, status, idx)
    pages_dir = _pages_dir(spec)
    sidecar_path = pages_dir / f"{page_name}.json"
    if scan is not None:
        sidecar = {**sidecar, _SCAN_KEY: scan}
    txt_path = pages_dir / f"{page_name}.txt"
    damaged = [txt_path.name] if txt_path.exists() and _read_text_or_none(txt_path) is None else []
    if preserve_edit:
        saved = _read_sidecar_or_none(sidecar_path)
        if saved is None:
            if sidecar_path.exists():
                damaged = [sidecar_path.name, txt_path.name]
        else:
            for key in (REPLACED_EDIT_KEY, UNVERIFIED_EDIT_KEY):
                if key in saved:
                    sidecar = {**sidecar, key: saved[key]}
            if isinstance(edit := saved.get("edited_text"), str):
                made_on = saved.get(EDIT_SCAN_KEY)
                if scan is not None and _edit_is_stale(sidecar_path, saved, scan):
                    sidecar = {**sidecar, REPLACED_EDIT_KEY: _set_edit_aside(spec, page_name, edit)}
                    _ = sidecar.pop(UNVERIFIED_EDIT_KEY, None)
                else:
                    sidecar = {**sidecar, "edited_text": edit}
                    text = edit
                    if made_on is not None:
                        sidecar[EDIT_SCAN_KEY] = made_on
                    elif scan is not None and _SCAN_KEY not in saved:
                        sidecar[UNVERIFIED_EDIT_KEY] = True
    _keep_damaged_copy(pages_dir, *damaged)
    pages_dir.mkdir(parents=True, exist_ok=True)
    write_text_atomic(sidecar_path, json.dumps(sidecar, indent=2))
    _ = (pages_dir / f"{page_name}.txt").write_text(text, encoding="utf-8")
    return sidecar, text


def _combined_page_text(spec: ProjectSpec, status: ProjectStatus) -> str:
    pages_dir = _pages_dir(spec)
    parts: list[str] = []
    for page in sorted(status.pages, key=lambda p: p.page_idx):
        text = _page_text(pages_dir, page.page_name)
        if text is not None:
            parts.append(text)
    return "\n\n".join(parts)


def write_combined_txt(spec: ProjectSpec, status: ProjectStatus) -> None:
    """Write the canonical combined text."""
    _write_project_combined_text(spec, _combined_page_text(spec, status))


def _write_project_combined_text(spec: ProjectSpec, text: str) -> None:
    _ = (get_project_dir(spec.project_id) / "combined.txt").write_text(text, encoding="utf-8")


# Match anything that looks like a filesystem-unsafe character; collapsed to "_".
_UNSAFE_FS_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename_stem(name: str, fallback: str) -> str:
    """Return a filesystem-safe stem derived from *name*, or *fallback*.

    Used to name the combined-text output file in ``spec.output_dir``.
    """
    cleaned = _UNSAFE_FS_CHARS.sub("_", name).strip("._-")
    return cleaned or fallback


def _output_dir(spec: ProjectSpec) -> Path | None:
    """Return spec.output_dir as a Path, or None when not configured."""
    if not spec.output_dir:
        return None
    return Path(spec.output_dir)


def write_output_page_files(
    spec: ProjectSpec,
    idx: int,
    page_name: str,
    text: str,
    sidecar_payload: JSONObject | None,
) -> None:
    """Mirror per-page outputs into ``spec.output_dir``.

    Always writes ``<output_dir>/<page_stem>.txt``.  When *sidecar_payload*
    is non-None, additionally writes ``<output_dir>/<page_stem>.json``.  The
    pipeline now always passes the sidecar payload (no save_json knob), so the
    ``.json`` mirror is always written when an output dir is configured; the
    ``None`` branch is retained only for callers that have no sidecar.  No-op
    when ``spec.output_dir`` is empty.
    """
    _ = idx  # kept for future per-index disambiguation; signature stays stable
    out = _output_dir(spec)
    if out is None:
        return
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(page_name).stem or page_name
    write_text_atomic(out / f"{stem}.txt", text)
    if sidecar_payload is not None:
        write_text_atomic(out / f"{stem}.json", json.dumps(sidecar_payload, indent=2))


def _holds(path: Path, text: str) -> bool:
    try:
        return path.read_text(encoding="utf-8") == text
    except (FileNotFoundError, UnicodeDecodeError):
        return False


def restore_page_outputs(spec: ProjectSpec, status: ProjectStatus) -> None:
    """Write the missing or different output files of every finished page."""
    out = _output_dir(spec)
    if out is None:
        return
    pages_dir = _pages_dir(spec)
    for page in status.pages:
        if page.state != "succeeded":
            continue
        stem = Path(page.page_name).stem or page.page_name
        for suffix in (".txt", ".json"):
            saved = pages_dir / f"{page.page_name}{suffix}"
            if not saved.is_file():
                continue
            text = _page_text(pages_dir, page.page_name) if suffix == ".txt" else read_text_file(saved)
            if text is not None and not _holds(out / f"{stem}{suffix}", text):
                out.mkdir(parents=True, exist_ok=True)
                write_text_atomic(out / f"{stem}{suffix}", text)


def write_combined_outputs(spec: ProjectSpec, status: ProjectStatus) -> None:
    """Publish both combined files from one read of the page text."""
    text = _combined_page_text(spec, status)
    _write_project_combined_text(spec, text)
    out = _output_dir(spec)
    if out is None:
        return
    out.mkdir(parents=True, exist_ok=True)
    stem = _safe_filename_stem(spec.name, "combined")
    write_text_atomic(out / f"{stem}.txt", text)


def list_output_files(spec: ProjectSpec, status: ProjectStatus) -> list[Path]:
    """Return the files in ``spec.output_dir`` that this job wrote.

    The folder can hold other files of the user. A file is from this job when
    the project directory has the app's own copy of it.
    """
    out = _output_dir(spec)
    if out is None:
        return []
    pages_dir = _pages_dir(spec)
    names = {
        f"{Path(page.page_name).stem or page.page_name}{suffix}"
        for page in status.pages
        for suffix in (".txt", ".json")
        if (pages_dir / f"{page.page_name}{suffix}").is_file()
    }
    if (get_project_dir(spec.project_id) / "combined.txt").is_file():
        names.add(f"{_safe_filename_stem(spec.name, 'combined')}.txt")
    return [out / name for name in sorted(names) if (out / name).is_file()]


def refresh_page_outputs(spec: ProjectSpec, idx: int) -> None:
    """Rebuild one page's mirror files and both combined texts from the canonical pages tree.

    Called after a saved edit or a single-page rerun so the ZIP download, which
    streams ``spec.output_dir``, matches what the page view shows.
    """
    _, status = read_project(spec.project_id)
    page_name = _page_name_for_idx(spec, status, idx)
    pages_dir = _pages_dir(spec)
    text = _page_text(pages_dir, page_name)
    if text is None:
        raise FileNotFoundError(f"Text not found for page {idx} in {spec.project_id}")
    sidecar_path = pages_dir / f"{page_name}.json"
    sidecar = _read_json_object(sidecar_path) if sidecar_path.exists() else None
    write_output_page_files(spec, idx, page_name, text, sidecar)
    write_combined_outputs(spec, status)


def list_projects() -> list[tuple[ProjectSpec, ProjectStatus]]:
    """Return all known projects from the projects root."""
    root = _projects_root()
    if not root.exists():
        return []
    results: list[tuple[ProjectSpec, ProjectStatus]] = []
    for proj_dir in sorted(root.iterdir()):
        proj_file = proj_dir / "project.json"
        if proj_file.exists():
            try:
                spec, status = read_project(proj_dir.name)
            except Exception:  # skip unreadable project dirs; listing must not fail
                logger.exception(
                    "Skipping unreadable project directory during listing",
                    extra={"context": f"read_project({proj_dir.name!r})"},
                )
                continue
            results.append((spec, status))
    return results


def delete_project(project_id: str, *, keep: str | None = None) -> None:
    """Delete a project directory. No-op if it doesn't exist.

    With *keep*, that file and the directory stay. ``project.json`` goes last,
    so a job that could not be deleted fully is still listed for another try.
    """
    proj_dir = get_project_dir(project_id)
    if not proj_dir.exists():
        return
    if proj_dir.is_symlink():
        raise OSError(f"Refusing to delete through a symbolic link: {proj_dir}")
    for path in sorted(proj_dir.iterdir(), key=lambda item: item.name == "project.json"):
        if path.name != keep:
            _remove_path(path)
    if keep is None:
        proj_dir.rmdir()


def _remove_path(path: Path) -> None:
    """Remove a file or folder. On Windows, wait for another reader to close it."""
    for attempts_left in reversed(range(10)):
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except PermissionError:
            if attempts_left == 0:
                raise
            time.sleep(0.05)
        else:
            return
