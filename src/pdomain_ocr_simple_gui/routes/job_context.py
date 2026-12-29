"""Connect job HTTP handlers to the app's job service."""

from __future__ import annotations

from contextlib import contextmanager
from threading import Event
from typing import TYPE_CHECKING, Annotated, cast

from fastapi import Depends, HTTPException, Request

from pdomain_ocr_simple_gui.desktop_shell.desktop_runtime import OCR_JOB_STOP_SIGNAL
from pdomain_ocr_simple_gui.jobs.job_service import (
    BatchCapacityError,
    JobConflictError,
    JobInputError,
    JobNotFoundError,
    JobService,
    JobStorageError,
)
from pdomain_ocr_simple_gui.statecharts.job_lifecycle import InvalidJobTransition

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping


def get_job_service(request: Request) -> JobService:
    """Resolve the service owned by the current app."""
    app: object = request.scope.get("app")
    state: object = getattr(app, "state", None)
    service: object = getattr(state, "job_service", None)
    if not isinstance(service, JobService):
        raise TypeError("Expected a JobService in app state")
    return service


JobServiceDependency = Annotated[JobService, Depends(get_job_service)]


def batch_stop_requested(request: Request) -> Callable[[], bool] | None:
    """Read the stop signal held by the desktop activity middleware."""
    state = cast("Mapping[str, object]", request.scope.get("state", {}))
    signal = state.get(OCR_JOB_STOP_SIGNAL)
    return signal.is_set if isinstance(signal, Event) else None


@contextmanager
def job_http_errors() -> Generator[None]:
    """Translate expected job service failures to HTTP responses."""
    try:
        yield
    except (JobInputError, InvalidJobTransition) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JobConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BatchCapacityError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except JobStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
