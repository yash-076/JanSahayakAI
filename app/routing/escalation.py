"""Task escalation (auto SLA, manual upward) and inter-department referral."""

from datetime import datetime, timezone
from typing import Any

import psycopg

from app.core.config import ESCALATION_LABELS, settings
from app.core.db import audit
from app.routing.priority import _ensure_utc, recompute_priority


def escalation_label(level: int) -> str:
    """Return human-readable label for an escalation level (0-3)."""
    return ESCALATION_LABELS.get(int(level), "Officer")


def auto_escalate(
    conn: psycopg.Connection,
    task: dict[str, Any],
    now: datetime | None = None,
) -> bool:
    """Auto-escalate an open task past 1x/2x/3x SLA; idempotent and never lowers level."""
    if task["status"] == "closed" or task.get("sla_due_at") is None:
        return False

    ref_now = _ensure_utc(now) if now else datetime.now(timezone.utc)
    created_at = _ensure_utc(task["created_at"])
    sla_hours = float(settings.sla_hours.get(task["urgency"], 168))
    elapsed_hours = (ref_now - created_at).total_seconds() / 3600.0

    if elapsed_hours >= 3.0 * sla_hours:
        target_level, multiple = 3, 3
    elif elapsed_hours >= 2.0 * sla_hours:
        target_level, multiple = 2, 2
    elif elapsed_hours > sla_hours:
        target_level, multiple = 1, 1
    else:
        return False

    current_level = int(task.get("escalation_level") or 0)
    if target_level <= current_level:
        return False

    reason = f"SLA exceeded: {multiple}x"
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE tasks
            SET escalation_level = %s,
                escalated_at = %s
            WHERE id = %s
            """,
            (target_level, ref_now, task["id"]),
        )
        cur.execute(
            """
            INSERT INTO escalations (
                task_id, kind, from_level, to_level, reason, actor
            )
            VALUES (%s, 'auto', %s, %s, %s, 'system')
            """,
            (task["id"], current_level, target_level, reason),
        )

    task["escalation_level"] = target_level
    audit(
        conn,
        actor="system",
        action="auto_escalated",
        entity="task",
        entity_id=str(task["id"]),
        detail={
            "from_level": current_level,
            "to_level": target_level,
            "reason": reason,
        },
    )
    recompute_priority(conn, task["id"], now=ref_now)
    return True


def escalate_up(
    conn: psycopg.Connection,
    task_id: int,
    officer: str,
    reason: str,
) -> dict[str, Any]:
    """Manually escalate a task one level higher (max 3) with a required reason."""
    if not reason or not reason.strip():
        raise ValueError("Reason is required for escalation")

    clean_reason = reason.strip()
    actor = f"officer:{officer.strip()}"

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, grievance_id, escalation_level, status
            FROM tasks
            WHERE id = %s
            """,
            (task_id,),
        )
        task = cur.fetchone()
        if not task:
            raise LookupError("Task not found")

        current_level = int(task.get("escalation_level") or 0)
        if current_level >= 3:
            raise ValueError("Task is already at maximum escalation level 3")

        new_level = current_level + 1
        mark_review = new_level == 3

        cur.execute(
            """
            UPDATE tasks
            SET escalation_level = %s,
                escalated_at = now(),
                needs_review = CASE WHEN %s THEN TRUE ELSE needs_review END
            WHERE id = %s
            """,
            (new_level, mark_review, task_id),
        )
        if mark_review:
            cur.execute(
                """
                UPDATE grievances
                SET needs_review = TRUE,
                    review_reason = COALESCE(review_reason || ', ', '') || 'escalated_to_level_3',
                    updated_at = now()
                WHERE id = %s
                """,
                (task["grievance_id"],),
            )

        cur.execute(
            """
            INSERT INTO escalations (
                task_id, kind, from_level, to_level, reason, actor
            )
            VALUES (%s, 'manual_up', %s, %s, %s, %s)
            """,
            (task_id, current_level, new_level, clean_reason, actor),
        )

    audit(
        conn,
        actor=actor,
        action="manual_escalated",
        entity="task",
        entity_id=str(task_id),
        detail={
            "from_level": current_level,
            "to_level": new_level,
            "reason": clean_reason,
        },
    )
    updated = recompute_priority(conn, task_id)
    updated["escalation_label"] = escalation_label(updated["escalation_level"])
    return updated


def refer_to_department(
    conn: psycopg.Connection,
    task_id: int,
    officer: str,
    to_department_code: str,
    reason: str,
) -> dict[str, Any]:
    """Create a linked assist task in another department while keeping the original open."""
    if not reason or not reason.strip():
        raise ValueError("Reason is required for referral")

    clean_reason = reason.strip()
    actor = f"officer:{officer.strip()}"

    with conn.cursor() as cur:
        cur.execute("SELECT * FROM tasks WHERE id = %s", (task_id,))
        original = cur.fetchone()
        if not original:
            raise LookupError("Task not found")

        cur.execute(
            "SELECT code FROM departments WHERE code = %s",
            (to_department_code,),
        )
        if not cur.fetchone():
            raise ValueError(f"Unknown department_code: {to_department_code}")

        if to_department_code == original["department_code"]:
            raise ValueError("Target department must differ from current department")

        cur.execute(
            "SELECT COUNT(*) AS cnt FROM tasks WHERE grievance_id = %s",
            (original["grievance_id"],),
        )
        count = int(cur.fetchone()["cnt"])
        suffix = chr(ord("A") + count) if count < 26 else f"T{count + 1}"

        orig_summary = original.get("summary") or original.get("description") or clean_reason
        assist_summary = f"Assist request: {orig_summary}"

        cur.execute(
            """
            INSERT INTO tasks (
                grievance_id, suffix, title, description, category,
                sub_type, summary, department_code, urgency,
                confidence, needs_review, related_task_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, FALSE, %s)
            RETURNING id, grievance_id, suffix, category, department_code, urgency,
                      related_task_id, escalation_level, status
            """,
            (
                original["grievance_id"],
                suffix,
                f"Assist: {original.get('title') or original['category']}",
                assist_summary,
                original["category"],
                original.get("sub_type"),
                assist_summary,
                to_department_code,
                original["urgency"],
                original.get("confidence"),
                task_id,
            ),
        )
        assist_task = cur.fetchone()

        cur.execute(
            """
            INSERT INTO escalations (
                task_id, kind, from_department, to_department, reason, actor
            )
            VALUES (%s, 'referral', %s, %s, %s, %s)
            """,
            (
                task_id,
                original["department_code"],
                to_department_code,
                clean_reason,
                actor,
            ),
        )

    audit(
        conn,
        actor=actor,
        action="referred",
        entity="task",
        entity_id=str(task_id),
        detail={
            "assist_task_id": assist_task["id"],
            "from_department": original["department_code"],
            "to_department": to_department_code,
            "reason": clean_reason,
        },
    )
    prio = recompute_priority(conn, assist_task["id"])
    assist_task["priority_score"] = prio["priority_score"]
    assist_task["priority_breakdown"] = prio["priority_breakdown"]
    assist_task["sla_due_at"] = prio["sla_due_at"]
    assist_task["escalation_label"] = escalation_label(assist_task["escalation_level"])
    return assist_task


def close_task(conn: psycopg.Connection, task_id: int, actor: str = "system") -> dict[str, Any]:
    """Close a task and close its parent grievance only when all sibling/assist tasks are closed."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE tasks
            SET status = 'closed'
            WHERE id = %s
            RETURNING id, grievance_id, status
            """,
            (task_id,),
        )
        task = cur.fetchone()
        if not task:
            raise LookupError("Task not found")

        cur.execute(
            """
            SELECT COUNT(*) AS remaining
            FROM tasks
            WHERE grievance_id = %s AND status != 'closed'
            """,
            (task["grievance_id"],),
        )
        remaining = int(cur.fetchone()["remaining"])
        if remaining == 0:
            cur.execute(
                """
                UPDATE grievances
                SET status = 'closed', updated_at = now()
                WHERE id = %s
                """,
                (task["grievance_id"],),
            )

    audit(
        conn,
        actor=actor,
        action="task_closed",
        entity="task",
        entity_id=str(task_id),
        detail={"parent_closed": remaining == 0},
    )
    return {"task_id": task_id, "status": "closed", "parent_closed": remaining == 0}
