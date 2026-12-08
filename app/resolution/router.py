"""Duplicate review and officer/citizen resolution endpoints."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.db import get_conn
from app.duplicates.service import merge_duplicate
from app.resolution.service import mark_officer_resolved, resolution_status

router = APIRouter()


class OfficerResolution(BaseModel):
    officer: str = Field(min_length=1, max_length=100, pattern=r'\S')
    note: str = Field(min_length=1, max_length=2000, pattern=r'\S')


class DuplicateRequest(OfficerResolution):
    parent_task_id: int = Field(gt=0)


@router.get('/tasks/{task_id}/resolution')
def read_resolution(task_id: int):
    with get_conn() as conn:
        try:
            return resolution_status(conn, task_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@router.post('/tasks/{task_id}/officer-resolved')
def officer_resolved(task_id: int, payload: OfficerResolution):
    with get_conn() as conn:
        try:
            return mark_officer_resolved(conn, task_id, payload.officer, payload.note)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc


@router.post('/tasks/{task_id}/duplicate')
def mark_duplicate(task_id: int, payload: DuplicateRequest):
    with get_conn() as conn:
        try:
            return merge_duplicate(conn, task_id, payload.parent_task_id, payload.officer, payload.note)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
