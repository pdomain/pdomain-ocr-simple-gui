"""Prove which running copy of the app owns an unfinished job.

Copies of the app can share one data folder. The copy that runs a job holds an
operating-system lock on a file in that job's folder. The system releases the
lock when the process ends for any reason, so a free lock on an unfinished job
means that its owner is gone.
"""

from __future__ import annotations

import logging

from filelock import FileLock, Timeout

from pdomain_ocr_simple_gui.storage import get_project_dir

logger = logging.getLogger(__name__)

_LOCK_NAME = "run.lock"


def claim_job(project_id: str) -> FileLock | None:
    """Take ownership of a job, or return ``None`` when a live copy owns it."""
    folder = get_project_dir(project_id)
    folder.mkdir(parents=True, exist_ok=True)
    lock = FileLock(folder / _LOCK_NAME, thread_local=False)
    try:
        _ = lock.acquire(timeout=0)
    except Timeout:
        return None
    return lock


def claim_abandoned_job(project_id: str) -> FileLock | None:
    """Take over an unfinished job only when its owner is provably gone.

    Versions up to v0.5.7 write no lock file. Such a job can still be running
    in an older copy, so it is not taken over.
    """
    if not (get_project_dir(project_id) / _LOCK_NAME).is_file():
        return None
    try:
        return claim_job(project_id)
    except OSError:
        logger.warning("Could not check who owns job %s", project_id, exc_info=True)
        return None
