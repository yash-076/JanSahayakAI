"""Deterministic priority scoring and SLA deadline calculation."""

from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.core.config import settings
from app.core.db import audit


def _ensure_utc(dt: datetime) -> datetime:
    """Return a timezone-aware UTC datetime."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_priority(
    urgency: str,
    cluster_size: int,
    days_open: float,
    recurring: bool,
    escalation_level: int = 0,
    duplicate_count: int = 1,
) -> tuple[float, dict[str, float]]:
    """Compute deterministic priority score and component breakdown."""
    severity = float(settings.severity_weights.get(urgency, 2.0))
    cluster_bonus = round(
        min(max(cluster_size - 1, 0), settings.cluster_bonus_cap)
        * settings.cluster_bonus_per_item,
        4,
    )
    age_bonus = round(
        min(max(days_open, 0.0), float(settings.age_bonus_cap_days))
        * settings.age_bonus_per_day,
        4,
    )
    recurrence_bonus = float(settings.recurrence_bonus) if recurring else 0.0
    overdue_bonus = float(settings.overdue_step_bonuses.get(escalation_level, 0.0))

    breakdown = {
        "severity": severity,
        "duplicate_bonus": round(min(max(duplicate_count - 1, 0), settings.cluster_bonus_cap) * settings.cluster_bonus_per_item, 4),
        "cluster_bonus": cluster_bonus,
        "age_bonus": age_bonus,
        "recurrence_bonus": recurrence_bonus,
        "overdue_bonus": overdue_bonus,
    }
    score = round(sum(breakdown.values()), 4)
    return score, breakdown


def sla_due(created_at: datetime, urgency: str) -> datetime:
    """Compute the fixed SLA deadline from task creation time and urgency."""
    hours = int(settings.sla_hours.get(urgency, 168))
    return _ensure_utc(created_at) + timedelta(hours=hours)


def is_overdue(
    sla_due_at: datetime | None, status: str, now: datetime | None = None
) -> bool:
    """Return True only when task is not closed and current time is past sla_due_at."""
    if sla_due_at is None or status == "closed":
        return False
    ref_now = _ensure_utc(now) if now else datetime.now(timezone.utc)
    return _ensure_utc(sla_due_at) < ref_now


def recompute_priority(
    conn: psycopg.Connection, task_id: int, now: datetime | None = None
) -> dict[str, Any]:
    """Recompute and persist priority_score, breakdown, and initial sla_due_at for a task."""
    ref_now = _ensure_utc(now) if now else datetime.now(timezone.utc)

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.id, t.urgency, t.category, t.cluster_id, t.created_at,
                   t.sla_due_at, t.priority_score, t.escalation_level,
                   t.status, g.ward_id
            FROM tasks t
            JOIN grievances g ON g.id = t.grievance_id
            WHERE t.id = %s
            """,
            (task_id,),
        )
        task = cur.fetchone()
        if not task:
            raise LookupError(f"Task {task_id} not found")

        cluster_size = 1
        if task["cluster_id"] is not None:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE cluster_id = %s",
                (task["cluster_id"],),
            )
            cluster_size = max(int(cur.fetchone()["cnt"]), 1)

        if task["cluster_id"] is not None:
            cur.execute(
                """
                SELECT 1
                FROM root_cause_alerts
                WHERE status IN ('pending', 'accepted')
                  AND (cluster_id = %s OR (ward_id = %s AND category = %s))
                LIMIT 1
                """,
                (task["cluster_id"], task["ward_id"], task["category"]),
            )
        else:
            cur.execute(
                """
                SELECT 1
                FROM root_cause_alerts
                WHERE status IN ('pending', 'accepted')
                  AND ward_id = %s
                  AND category = %s
                LIMIT 1
                """,
                (task["ward_id"], task["category"]),
            )
        recurring = cur.fetchone() is not None

        created_at = _ensure_utc(task["created_at"])
        days_open = max((ref_now - created_at).total_seconds() / 86400.0, 0.0)
        escalation_level = int(task.get("escalation_level") or 0)

        cur.execute("SELECT count(DISTINCT grievance_id) AS report_count FROM tasks WHERE id = (SELECT COALESCE(duplicate_of_task_id,id) FROM tasks WHERE id=%s) OR duplicate_of_task_id = (SELECT COALESCE(duplicate_of_task_id,id) FROM tasks WHERE id=%s)", (task_id,task_id))
        duplicate_row = cur.fetchone()
        duplicate_count = int(duplicate_row["report_count"]) if duplicate_row else 1

        score, breakdown = compute_priority(
            urgency=task["urgency"],
            cluster_size=cluster_size,
            days_open=days_open,
            recurring=recurring,
            escalation_level=escalation_level,
            duplicate_count=duplicate_count,
        )

        computed_sla = task["sla_due_at"] or sla_due(created_at, task["urgency"])
        old_score = float(task["priority_score"] or 0.0)

        cur.execute(
            """
            UPDATE tasks
            SET priority_score = %s,
                priority_breakdown = %s,
                sla_due_at = COALESCE(sla_due_at, %s)
            WHERE id = %s
            RETURNING id, priority_score, priority_breakdown, sla_due_at, escalation_level
            """,
            (score, Jsonb(breakdown), computed_sla, task_id),
        )
        updated = cur.fetchone()

    if abs(score - old_score) > 0.5:
        audit(
            conn,
            actor="system",
            action="priority_recomputed",
            entity="task",
            entity_id=str(task_id),
            detail={
                "old_score": old_score,
                "new_score": score,
                "breakdown": breakdown,
            },
        )

    return updated


def refresh_all(
    conn: psycopg.Connection, now: datetime | None = None
) -> dict[str, int]:
    """Recompute priority and run auto-escalation for every open task."""
    from app.routing.escalation import auto_escalate

    ref_now = _ensure_utc(now) if now else datetime.now(timezone.utc)

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, urgency, status, created_at, sla_due_at, escalation_level
            FROM tasks
            WHERE status != 'closed'
            ORDER BY id
            """
        )
        open_tasks = list(cur.fetchall())

    newly_escalated = 0
    for task in open_tasks:
        escalated = auto_escalate(conn, task, now=ref_now)
        if escalated:
            newly_escalated += 1
        else:
            recompute_priority(conn, task["id"], now=ref_now)

    return {"updated": len(open_tasks), "newly_escalated": newly_escalated}
