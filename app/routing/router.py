"""FastAPI routes for task priority, SLA refresh, escalation, and department referral."""

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.db import get_conn
from app.routing.escalation import escalate_up, refer_to_department
from app.routing.coordination import refer_many
from app.routing.priority import refresh_all
from app.routing.service import (
    get_department_stats,
    get_task_by_id,
    get_task_escalations,
    list_audit_log,
    list_escalated_tasks,
    list_tasks,
)

router = APIRouter()


class EscalateRequest(BaseModel):
    """Request payload for manual upward escalation."""

    officer: str = Field(min_length=1, max_length=100, pattern=r"\S")
    reason: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    target_level: int | None = Field(default=None, ge=1, le=3)


class ReferRequest(BaseModel):
    """Request payload for referring a task to another department."""

    officer: str = Field(min_length=1, max_length=100, pattern=r"\S")
    to_department_code: str = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=2000, pattern=r"\S")


class ReferManyRequest(BaseModel):
    officer: str = Field(min_length=1, max_length=100, pattern=r"\S")
    department_codes: list[str] = Field(min_length=1, max_length=10)
    reason: str = Field(min_length=1, max_length=2000, pattern=r"\S")


@router.post("/tasks/{task_id}/refer-many")
def refer_to_multiple_departments(task_id: int, payload: ReferManyRequest) -> dict[str, Any]:
    """Create coordinated work for all selected desks in one transaction."""
    with get_conn() as conn:
        try:
            return refer_many(conn, task_id, payload.officer, payload.department_codes, payload.reason)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc


@router.get("/tasks")
def get_tasks(
    department: str | None = Query(default=None),
    status: str | None = Query(default=None),
    sort: str = Query(default="priority"),
) -> list[dict[str, Any]]:
    """List tasks sorted by priority_score DESC (or newest)."""
    with get_conn() as conn:
        return list_tasks(conn, department=department, status=status, sort=sort)


@router.get("/tasks/{task_id}")
def get_task(task_id: int) -> dict[str, Any]:
    """Fetch a single task with priority breakdown, sla_due_at, and overdue flag."""
    with get_conn() as conn:
        task = get_task_by_id(conn, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.post("/priority/refresh")
def refresh_priorities() -> dict[str, int]:
    """Recompute priorities and run auto-escalation across all open tasks."""
    with get_conn() as conn:
        return refresh_all(conn)


@router.post("/tasks/{task_id}/escalate")
def escalate_task_endpoint(task_id: int, payload: EscalateRequest) -> dict[str, Any]:
    """Manually escalate a task to the next authority level."""
    with get_conn() as conn:
        try:
            return escalate_up(
                conn,
                task_id=task_id,
                officer=payload.officer,
                reason=payload.reason,
                **({"target_level": payload.target_level} if payload.target_level is not None else {}),
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/refer")
def refer_task_endpoint(task_id: int, payload: ReferRequest) -> dict[str, Any]:
    """Create a linked assist task in another department."""
    with get_conn() as conn:
        try:
            return refer_to_department(
                conn,
                task_id=task_id,
                officer=payload.officer,
                to_department_code=payload.to_department_code,
                reason=payload.reason,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/tasks/{task_id}/escalations")
def get_escalations_endpoint(task_id: int) -> list[dict[str, Any]]:
    """Return escalation and referral history for a task."""
    with get_conn() as conn:
        task = get_task_by_id(conn, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return get_task_escalations(conn, task_id)


@router.get("/escalated")
def get_escalated_tasks(level: int | None = Query(default=None)) -> list[dict[str, Any]]:
    """List tasks at escalation_level >= 1 (or a specific level), sorted by priority."""
    with get_conn() as conn:
        return list_escalated_tasks(conn, level=level)


@router.get("/stats/departments")
def department_stats() -> dict[str, Any]:
    """Return per-department performance metrics and clustering/review impact summary."""
    with get_conn() as conn:
        return get_department_stats(conn)


@router.get("/audit")
def read_audit_log(
    entity: str | None = Query(default=None),
    action: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[dict[str, Any]]:
    """Return recent audit_log entries filtered by entity and/or action."""
    with get_conn() as conn:
        return list_audit_log(conn, entity=entity, action=action, limit=limit)
