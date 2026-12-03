"""Word overlay route for the page editor."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from pdomain_ocr_simple_gui.jobs.page_words import load_page_words
from pdomain_ocr_simple_gui.storage import validate_project_id

router = APIRouter()


class Bbox(BaseModel):
    """Bounding box in page-relative coordinates (0.0-1.0)."""

    x: float
    y: float
    w: float
    h: float


class Word(BaseModel):
    """A single OCR word with position and confidence."""

    text: str
    bbox: Bbox
    confidence: float


class WordsResponse(BaseModel):
    """Response body for GET /api/pages/{job_id}/{idx}/words."""

    words: list[Word]


@router.get(
    "/api/pages/{job_id}/{idx}/words",
    response_model=WordsResponse,
)
def get_words(job_id: str, idx: int) -> WordsResponse:
    """Return word overlays for the given page.

    Each word includes its text, a page-relative bounding box
    ``{x, y, w, h}`` (values in 0.0-1.0 range), and the OCR confidence
    score.  Returns 400 if ``job_id`` fails traversal validation, 404 if
    the job or page sidecar does not exist.
    """
    try:
        validate_project_id(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload = load_page_words(job_id, idx)
    if payload is None:
        raise HTTPException(status_code=404, detail="page not found")
    return WordsResponse(words=[Word.model_validate(w) for w in payload])
