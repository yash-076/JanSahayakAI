"""Operational workspace, transparent estimates, and measured quality APIs."""

from time import perf_counter
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from app.core.db import get_conn, audit
from app.intake.extract import extract
from app.intake.masking import mask_pii
from app.intake.schemas import Category, Urgency, SpokenDialect
from app.intelligence.service import overview, task_estimate
from app.intelligence.quality import score_transcripts
from app.routing.coordination import build_support_plan

router = APIRouter()


@router.get("/catalog")
def catalog():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT code, name FROM departments ORDER BY name")
        departments = list(cur.fetchall())
        cur.execute("SELECT DISTINCT district FROM grievances WHERE district IS NOT NULL ORDER BY district")
        districts = [r["district"] for r in cur.fetchall()]
    return {"departments": departments, "categories": [c.value for c in Category], "districts": districts}


@router.get("/intelligence/overview")
def operations_overview(district: str | None = None, category: Category | None = None, days: int = Query(14, ge=7, le=90)):
    with get_conn() as conn:
        return overview(conn, district, category.value if category else None, days)


@router.get("/tasks/{task_id}/estimate")
def estimate(task_id: int):
    with get_conn() as conn:
        result = task_estimate(conn, task_id)
    if result is None:
        raise HTTPException(404, "Task not found")
    return result


@router.get("/tasks/{task_id}/workflow")
def workflow(task_id: int):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, assigned_to, status, updated_at, resolved_at FROM tasks WHERE id = %s", (task_id,))
        result = cur.fetchone()
    if result is None:
        raise HTTPException(404, "Task not found")
    return result


class WorkflowUpdate(BaseModel):
    officer: str = Field(min_length=1, max_length=100, pattern=r"\S")
    assigned_to: str | None = Field(default=None, max_length=100)
    status: Literal["open", "scheduled", "in_progress", "awaiting_verification"]
    note: str = Field(min_length=1, max_length=2000, pattern=r"\S")


@router.post("/tasks/{task_id}/workflow")
def update_workflow(task_id: int, payload: WorkflowUpdate):
    from app.resolution.service import mark_officer_resolved, cancel_pending, group, lock_workflow, _set_group
    with get_conn() as conn, conn.cursor() as cur:
        lock_workflow(conn)
        try:
            _, root_id, members = group(conn, task_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        if root_id != task_id:
            raise HTTPException(409, f"Manage parent task {root_id}; this report is a linked duplicate.")
        if payload.status == "awaiting_verification":
            try:
                return mark_officer_resolved(conn, task_id, payload.officer, payload.note)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
        cancel_pending(conn, task_id, "officer_changed_work_status")
        cur.execute("SELECT id, status FROM tasks WHERE id = %s FOR UPDATE", (task_id,))
        existing = cur.fetchone()
        if not existing:
            raise HTTPException(404, "Task not found")
        if existing["status"] == "closed":
            raise HTTPException(409, "Closed tasks must be reopened by a citizen verification decision.")
        cur.execute("UPDATE tasks SET assigned_to = %s, status = %s WHERE id = %s RETURNING id, assigned_to, status, updated_at", (payload.assigned_to, payload.status, task_id))
        result = cur.fetchone()
        _set_group(conn, members, payload.status)
        note, _ = mask_pii(payload.note)
        audit(conn, payload.officer, "workflow_updated", "task", str(task_id), {"status": payload.status, "assigned_to": payload.assigned_to, "note": note})
    return result


@router.get("/grievance/{public_id}/timeline")
def timeline(public_id: str):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM grievances WHERE public_id = %s", (public_id,))
        grievance = cur.fetchone()
        if not grievance:
            raise HTTPException(404, "Complaint not found")
        cur.execute("SELECT id FROM tasks WHERE grievance_id = %s", (grievance["id"],))
        task_ids = [str(r["id"]) for r in cur.fetchall()]
        cur.execute("""
            SELECT id, actor, action, entity, entity_id, detail, created_at FROM audit_log
            WHERE (entity = 'grievance' AND entity_id = %s)
               OR (entity = 'task' AND entity_id = ANY(%s))
            ORDER BY created_at ASC, id ASC LIMIT 100
        """, (public_id, task_ids))
        return list(cur.fetchall())


class TranscriptSample(BaseModel):
    reference: str = Field(min_length=1, max_length=2000)
    hypothesis: str = Field(max_length=2000)


class QualityRequest(BaseModel):
    dialect: SpokenDialect
    samples: list[TranscriptSample] = Field(min_length=1, max_length=50)


@router.post("/quality/transcripts")
def evaluate_transcripts(payload: QualityRequest):
    try:
        metrics = score_transcripts([s.model_dump() for s in payload.samples])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO quality_runs (dialect, sample_count, metrics) VALUES (%s, %s, %s) RETURNING id, created_at", (payload.dialect, len(payload.samples), Jsonb(metrics)))
        run = cur.fetchone()
        audit(conn, "evaluator", "quality_evaluated", "quality_run", str(run["id"]), {"dialect": payload.dialect, "wer": metrics["wer"]})
    return {**metrics, **run, "dialect": payload.dialect}


@router.get("/quality/runs")
def quality_runs():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, dialect, sample_count, metrics, created_at FROM quality_runs ORDER BY id DESC LIMIT 20")
        return list(cur.fetchall())


class RoutingSample(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    category: Category
    urgency: Urgency
    department: str | None = Field(default=None, max_length=30)


class RoutingBenchmark(BaseModel):
    samples: list[RoutingSample] = Field(min_length=1, max_length=10)


@router.post("/quality/routing")
def routing_benchmark(payload: RoutingBenchmark):
    results = []
    def load_mapping():
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT category, department_code FROM category_map")
            return {row["category"]: row["department_code"] for row in cur.fetchall() if row["category"] != "other"}
    mapping = load_mapping() if any(sample.department for sample in payload.samples) else {}
    for sample in payload.samples:
        masked, _ = mask_pii(sample.text)
        started = perf_counter()
        output = extract(masked)
        latency_ms = round((perf_counter() - started) * 1000)
        if any(issue.supporting_actions for issue in output.issues) and not mapping:
            mapping = load_mapping()
        plan = build_support_plan(output, masked, mapping.get)
        predicted = {issue.category for issue in output.issues} | {Category(action["category"]) for action in plan["actions"]}
        critical = any(issue.urgency == Urgency.critical for issue in output.issues)
        predicted_desks = sorted({mapping[c.value] for c in predicted if c.value in mapping})
        results.append({"expected_category": sample.category.value, "predicted_categories": sorted(c.value for c in predicted),
            "correct": sample.category in predicted, "expected_critical": sample.urgency == Urgency.critical,
            "predicted_critical": critical, "latency_ms": latency_ms,
            "expected_department": sample.department, "predicted_departments": predicted_desks,
            "department_correct": sample.department in predicted_desks if sample.department else None})
    critical_cases = sum(r["expected_critical"] for r in results)
    labeled_desks = [r for r in results if r["department_correct"] is not None]
    return {"sample_count": len(results), "category_accuracy": sum(r["correct"] for r in results) / len(results),
            "routing_accuracy": sum(r["department_correct"] for r in labeled_desks) / len(labeled_desks) if labeled_desks else None,
            "critical_recall": sum(r["expected_critical"] and r["predicted_critical"] for r in results) / critical_cases if critical_cases else None,
            "mean_latency_ms": round(sum(r["latency_ms"] for r in results) / len(results)), "samples": results,
            "note": "Scores primary and evidence-grounded supporting categories and optional expected-desk inclusion using the configured mapping. Uncertain supporting work is held for review. Latency measures AI analysis only. Small or synthetic sample sets do not establish production accuracy."}
