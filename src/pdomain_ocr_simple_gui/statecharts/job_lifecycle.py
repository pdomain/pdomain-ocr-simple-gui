from __future__ import annotations

from typing import TYPE_CHECKING, Literal, cast, final

from statemachine import State, StateMachine
from statemachine.exceptions import StateMachineError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pdomain_ocr_simple_gui.models import PageResult

JobState = Literal["new", "queued", "running", "succeeded", "failed", "cancelled"]
JobLifecycleEvent = Literal[
    "queue",
    "start",
    "succeed",
    "fail",
    "cancel",
    "rerun_requested",
    "page_rerun",
]
JOB_STATES: tuple[JobState, ...] = ("new", "queued", "running", "succeeded", "failed", "cancelled")


class InvalidJobTransition(ValueError):  # noqa: N818
    """Raised when a job lifecycle event cannot be applied."""


@final
class JobLifecycleMachine(StateMachine):
    """Runtime statechart for backend job lifecycle transitions."""

    new = State("new", initial=True)
    queued = State("queued")
    running = State("running")
    succeeded = State("succeeded")
    failed = State("failed")
    cancelled = State("cancelled")

    queue = new.to(queued)
    start = queued.to(running)
    succeed = running.to(succeeded)
    fail = queued.to(failed) | running.to(failed)
    cancel = queued.to(cancelled) | running.to(cancelled)
    rerun_requested = succeeded.to(queued) | failed.to(queued) | cancelled.to(queued)
    # Single-page reruns keep the rest of the project intact.
    page_rerun = succeeded.to(running) | failed.to(running) | cancelled.to(running)


JOB_LIFECYCLE_BEHAVIOR: dict[tuple[str, str, str], tuple[str, ...]] = {
    ("new", "queue", "queued"): ("B-HOME-011",),
}


def narrow_job_state(state: str) -> JobState:
    """Validate a wire-level state string before applying a job transition."""
    if state not in JOB_STATES:
        raise InvalidJobTransition(f"not a valid job state: {state!r}")
    return state


def transition_job_state(current: JobState, event: JobLifecycleEvent) -> JobState:
    """Apply a lifecycle event and return the next job state."""
    try:
        machine = JobLifecycleMachine(start_value=current)
        machine.send(event)  # pyright: ignore[reportUnknownMemberType] python-statemachine dispatch is dynamic.
    except StateMachineError as exc:
        raise InvalidJobTransition(f"cannot apply {event!r} from {current!r}") from exc
    next_state = cast("object", machine.current_state_value)
    if next_state not in JOB_STATES:
        raise InvalidJobTransition(f"invalid statechart result {next_state!r}")
    return next_state


def assert_job_transition(current: JobState, event: JobLifecycleEvent) -> JobState:
    """Validate a lifecycle event and return the next job state."""
    return transition_job_state(current, event)


# Maps (current, target) aggregate states to the machine event that models
# that move. Keeps per-page aggregation on the same validated transition
# path as every other job-state change, instead of writing the target state
# directly.
_AGG_EVENT: dict[tuple[JobState, JobState], JobLifecycleEvent] = {
    ("queued", "running"): "start",
    ("running", "succeeded"): "succeed",
    ("running", "failed"): "fail",
    ("running", "cancelled"): "cancel",
    ("queued", "failed"): "fail",
    ("succeeded", "running"): "page_rerun",
    ("failed", "running"): "page_rerun",
    ("cancelled", "running"): "page_rerun",
    ("succeeded", "queued"): "rerun_requested",
    ("failed", "queued"): "rerun_requested",
    ("cancelled", "queued"): "rerun_requested",
}


def aggregate_pages_state(pages: Sequence[PageResult], current: JobState) -> JobState:
    """Aggregate per-page states into the overall job state.

    Running pages take precedence. A completed page rerun cannot leave an
    unscheduled job queued. Previously cancelled pages keep the job cancelled
    until they succeed or a page fails.

    The target is then reached by firing the machine event mapped in
    ``_AGG_EVENT`` for ``(current, target)``, so every aggregation result
    is a validated statechart transition rather than a directly-assigned
    state. An unmapped ``(current, target)`` pair raises
    ``InvalidJobTransition``, surfacing any divergence between this
    function's precedence and the machine's allowed moves instead of
    masking it.
    """
    all_states = {p.state for p in pages}
    target: JobState
    if "running" in all_states:
        target = "running"
    elif "failed" in all_states:
        target = "failed"
    elif all_states == {"succeeded"}:
        target = "succeeded"
    elif current == "running" and "queued" in all_states:
        # A page rerun never schedules work for other pages.
        target = "failed"
    elif "queued" in all_states:
        target = "queued"
    elif "cancelled" in all_states:
        target = "cancelled"
    else:
        target = current
    if target == current:
        return current
    try:
        event = _AGG_EVENT[(current, target)]
    except KeyError as exc:
        raise InvalidJobTransition(f"no aggregation event mapped for {current!r} -> {target!r}") from exc
    return transition_job_state(current, event)
