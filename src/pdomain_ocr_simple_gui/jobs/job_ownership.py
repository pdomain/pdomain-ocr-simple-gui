"""Prove which running copy of the app owns an unfinished job.

Copies of the app can share one data folder. The copy that runs a job holds an
operating-system lock on a file in that job's folder. The system releases the
lock when the process ends for any reason, so a free lock on an unfinished job
means that its owner is gone. This holds only for a job whose stored status has
the ``run_lock`` mark: versions up to v0.5.7 run jobs without a lock.
"""

from __future__ import annotations

import logging
import sys
from contextlib import suppress
from pathlib import Path

from filelock import FileLock, Timeout

from pdomain_ocr_simple_gui.storage import get_project_dir

logger = logging.getLogger(__name__)

LOCK_NAME = "run.lock"


def claim_job(project_id: str) -> FileLock | None:
    """Take ownership of a job, or return ``None`` when a live copy owns it.

    Check first that the job may be claimed. Give the lock to ``release_job``.
    """
    folder = get_project_dir(project_id)
    folder.mkdir(parents=True, exist_ok=True)
    # Fail rather than fall back to a lock that outlives a crashed app.
    lock = FileLock(folder / LOCK_NAME, thread_local=False, fallback_to_soft=False)
    try:
        _ = lock.acquire(timeout=0)
    except Timeout:
        return None
    return lock


def release_job(lock: FileLock) -> None:
    """Give up a claim and remove its file, and the folder if nothing else is in it."""
    path = Path(lock.lock_file)
    if sys.platform != "win32":
        # Safe only while the lock is held: filelock refuses a lock on a removed file.
        # Windows cannot remove an open file. There, filelock removes it on release.
        with suppress(OSError):
            path.unlink()
    lock.release()
    with suppress(OSError):
        path.parent.rmdir()


def is_claimed(project_id: str) -> bool:
    """Tell whether a copy holds the lock. When in doubt, say that one does."""
    if not (get_project_dir(project_id) / LOCK_NAME).exists():
        return False
    lock = claim_abandoned_job(project_id)
    if lock is None:
        return True
    release_job(lock)
    return False


def claim_abandoned_job(project_id: str) -> FileLock | None:
    """Take over an unfinished job with a ``run_lock`` mark when its owner is gone."""
    try:
        return claim_job(project_id)
    except OSError:
        logger.warning("Could not check who owns job %s", project_id, exc_info=True)
        return None
