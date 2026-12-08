"""Deterministic routing, grievance creation, and review queue service."""

from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.clusters.service import assign_cluster
from app.clusters.embed import embed_text
from app.resolution.service import lock_workflow
from app.core.config import settings
from app.core.errors import require_location, confirmed_text_location
from app.core.db import audit
from app.intake.extract import extract
from app.intake.masking import mask_pii
from app.intake.schemas import Category
from app.routing.escalation import escalation_label
from app.routing.priority import is_overdue, recompute_priority
from app.routing.coordination import build_support_plan, refer_work
from app.duplicates.service import link_registered_tasks, attach_duplicate_details


def department_for(conn: psycopg.Connection, category: str) -> str | None:
    """Look up department_code for a category; returns None for 'other' or unknown."""
    if category == Category.other.value:
        return None
    with conn.cursor() as cur:
        cur.execute(
            "SELECT department_code FROM category_map WHERE category = %s",
            (category,),
        )
        row = cur.fetchone()
    return row["department_code"] if row else None


def ward_for(
    conn: psycopg.Connection, lat: float | None, lng: float | None
) -> int | None:
    """Find ward_id containing (lat, lng) using PostGIS ST_Contains."""
    if lat is None or lng is None:
        return None
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id
            FROM wards
            WHERE geom IS NOT NULL
              AND ST_Contains(geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326))
            LIMIT 1
            """,
            (lng, lat),
        )
        row = cur.fetchone()
    return row["id"] if row else None


def _next_public_id(conn: psycopg.Connection) -> str:
    """Generate the next JS-<4+ digit> public grievance identifier."""
    with conn.cursor() as cur:
        cur.execute("SELECT nextval('grievance_public_seq') AS seq")
        row = cur.fetchone()
    return f"JS-{row['seq']:04d}"


def create_grievance(
    conn: psycopg.Connection,
    raw_text: str,
    lat: float | None = None,
    lng: float | None = None,
    location_text: str | None = None,
    channel: str = "web",
    force_needs_review: bool = False,
    extra_review_reason: str | None = None,
    location_resolution: dict | None = None,
    dialect: str | None = None,
) -> dict[str, Any]:
    """Mask PII, extract issues, route to departments, and persist grievance + tasks."""
    from app.access.service import own_complaint
    written_location = confirmed_text_location(location_resolution, raw_text)
    if not written_location:
        require_location(lat, lng)
    masked_text, findings = mask_pii(raw_text)
    extraction = extract(masked_text, **({"dialect": dialect} if dialect else {}))

    effective_location_text = written_location or location_text or extraction.location_text
    precise = (location_resolution or {}).get("precision", "pin") in {"pin", "landmark"}
    ward_id = ward_for(conn, lat, lng) if precise else None
    public_id = _next_public_id(conn)

    resolved_depts = [
        department_for(conn, issue.category.value) for issue in extraction.issues
    ]
    support_plan = build_support_plan(extraction, masked_text, lambda category: department_for(conn, category)) if any(issue.supporting_actions for issue in extraction.issues) else {"actions": [], "review_indexes": set(), "reasons": {index: issue.routing_reason for index, issue in enumerate(extraction.issues) if issue.routing_reason}}

    reasons: list[str] = []
    if extraction.overall_confidence < settings.review_threshold:
        reasons.append("low_confidence")
    if any(issue.confidence < settings.review_threshold for issue in extraction.issues):
        reasons.append("low_issue_confidence")
    if any(issue.category == Category.other for issue in extraction.issues):
        reasons.append("category_other")
    if any(dept is None for dept in resolved_depts):
        reasons.append("missing_department")
    if lat is None and lng is None and not effective_location_text:
        reasons.append("missing_location")
    if extra_review_reason:
        reasons.append(extra_review_reason)
    if support_plan["review_indexes"]:
        reasons.append("supporting_department_review")

    needs_review = force_needs_review or len(reasons) > 0
    review_reason = ", ".join(reasons) if reasons else None

    # Provider calls finish before locking shared work. Acquiring the workflow
    # lock before cluster writes also avoids a lock-order cycle with the worker.
    prepared_embeddings = [
        embed_text(f"{issue.category.value}: {issue.summary or ''}".strip())
        for issue in extraction.issues
    ] + [
        embed_text(f"{action['category']}: {action['summary'] or ''}".strip())
        for action in support_plan['actions']
    ]
    lock_workflow(conn)

    with conn.cursor() as cur:
        if lat is not None and lng is not None:
            cur.execute(
                """
                INSERT INTO grievances (
                    public_id, raw_text, masked_text, location, location_text,
                    ward_id, channel, language, pii_findings,
                    overall_confidence, needs_review, review_reason
                )
                VALUES (
                    %s, %s, %s,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING id
                """,
                (
                    public_id,
                    raw_text,
                    masked_text,
                    lng,
                    lat,
                    effective_location_text,
                    ward_id,
                    channel,
                    extraction.language,
                    Jsonb(findings),
                    extraction.overall_confidence,
                    needs_review,
                    review_reason,
                ),
            )
        else:
            cur.execute(
                """
                INSERT INTO grievances (
                    public_id, raw_text, masked_text, location_text,
                    ward_id, channel, language, pii_findings,
                    overall_confidence, needs_review, review_reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    public_id,
                    raw_text,
                    masked_text,
                    effective_location_text,
                    ward_id,
                    channel,
                    extraction.language,
                    Jsonb(findings),
                    extraction.overall_confidence,
                    needs_review,
                    review_reason,
                ),
            )
        grievance_id = cur.fetchone()["id"]
        own_complaint(conn, grievance_id)

        created_tasks: list[dict[str, Any]] = []
        for idx, (issue, dept) in enumerate(zip(extraction.issues, resolved_depts)):
            suffix = chr(ord("A") + idx) if idx < 26 else f"T{idx + 1}"
            task_needs_review = (
                dept is None
                or issue.category == Category.other
                or extraction.overall_confidence < settings.review_threshold
                or issue.confidence < settings.review_threshold
                or force_needs_review
                or idx in support_plan["review_indexes"]
            )
            cur.execute(
                """
                INSERT INTO tasks (
                    grievance_id, suffix, title, description, category,
                    sub_type, summary, department_code, urgency,
                    confidence, needs_review
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, suffix, category, department_code, urgency
                """,
                (
                    grievance_id,
                    suffix,
                    issue.sub_type,
                    issue.summary,
                    issue.category.value,
                    issue.sub_type,
                    issue.summary,
                    dept,
                    issue.urgency.value,
                    issue.confidence,
                    task_needs_review,
                ),
            )
            created_tasks.append(cur.fetchone())
            if idx in support_plan["reasons"]:
                routing_reason, _ = mask_pii(support_plan["reasons"][idx])
                cur.execute("UPDATE tasks SET routing_reason = %s WHERE id = %s", (routing_reason, created_tasks[-1]["id"]))
                created_tasks[-1]["routing_reason"] = routing_reason

    if location_resolution:
        with conn.cursor() as cur:
            cur.execute("UPDATE grievances SET location_resolution = %s WHERE id = %s", (Jsonb(location_resolution), grievance_id))

    primary_tasks = list(created_tasks)
    for action in support_plan["actions"]:
        source = primary_tasks[action["issue_index"]]
        support = refer_work(conn, source["id"], "system", action["department"], action["reason"],
                             category=action["category"], summary=action["summary"], confidence=action["confidence"],
                             automated=True, compute_priority=False)
        created_tasks.append(support)

    # Compute initial deterministic priority and fixed SLA deadline (cluster size = 1),
    # then embed & assign geo-semantic duplicate cluster (which refreshes cluster priorities).
    # TODO(Phase 4): call recompute_priority(conn, task_id) after a root-cause alert.
    for t, vector in zip(created_tasks, prepared_embeddings):
        prio = recompute_priority(conn, t["id"])
        cluster_res = assign_cluster(conn, t["id"], prepared_embedding=vector)
        t["cluster_id"] = cluster_res.get("cluster_id")
        if t["cluster_id"] is not None:
            prio = recompute_priority(conn, t["id"])
        t["priority_score"] = prio["priority_score"]
        t["priority_breakdown"] = prio["priority_breakdown"]
        t["sla_due_at"] = prio["sla_due_at"]
        t["escalation_level"] = prio["escalation_level"]

    link_registered_tasks(conn, [task["id"] for task in created_tasks])
    attach_duplicate_details(conn, created_tasks)

    audit(
        conn,
        actor="system",
        action="pii_masked",
        entity="grievance",
        entity_id=public_id,
        detail={"findings": findings},
    )
    audit(
        conn,
        actor="ai",
        action="extracted",
        entity="grievance",
        entity_id=public_id,
        detail=extraction.model_dump(mode="json"),
    )
    audit(
        conn,
        actor="system",
        action="routed",
        entity="grievance",
        entity_id=public_id,
        detail={
            "needs_review": needs_review,
            "review_reason": review_reason,
            "tasks": [
                {
                    "id": t["id"],
                    "suffix": t["suffix"],
                    "department": t["department_code"],
                }
                for t in created_tasks
            ],
        },
    )

    result = {
        "public_id": public_id,
        "tasks": [
            {
                "id": t["id"],
                "suffix": t["suffix"],
                "category": t["category"],
                "department": t["department_code"],
                "urgency": t["urgency"],
                "duplicate_of_task_id": t.get("duplicate_of_task_id"),
                "canonical_task_id": t.get("canonical_task_id", t["id"]),
                "parent_public_id": t.get("parent_public_id"),
                "is_duplicate": t.get("is_duplicate", False),
                "report_count": t.get("report_count", 1),
                "related_task_id": t.get("related_task_id"),
                "routing_role": "support" if t.get("related_task_id") else "primary",
                "routing_reason": t.get("routing_reason", ""),
                "priority_score": t.get("priority_score", 0.0),
                "priority_breakdown": t.get("priority_breakdown", {}),
                "sla_due_at": t.get("sla_due_at"),
                "escalation_level": t.get("escalation_level", 0),
                "escalation_label": escalation_label(t.get("escalation_level", 0)),
            }
            for t in created_tasks
        ],
        "needs_review": needs_review,
        "departments": sorted({t["department_code"] for t in created_tasks if t["department_code"]}),
        "review_reason": review_reason,
        "masked_text": masked_text,
        "original_text": raw_text,
    }
    from app.access.service import identity
    if identity.get() and identity.get()['role'] == 'citizen':
        safe_task_keys = {'id','suffix','category','department','urgency','sla_due_at','escalation_level','escalation_label'}
        result['tasks'] = [{key:value for key,value in task.items() if key in safe_task_keys} for task in result['tasks']]
    return result


def get_grievance_by_public_id(
    conn: psycopg.Connection, public_id: str
) -> dict[str, Any] | None:
    """Fetch a parent grievance and its child tasks by public_id."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, masked_text, location_text, ward_id,
                   channel, language, overall_confidence, status,
                   needs_review, review_reason, created_at, location_resolution,
                   ST_Y(location::geometry) AS lat, ST_X(location::geometry) AS lng
            FROM grievances
            WHERE public_id = %s
            """,
            (public_id,),
        )
        grievance = cur.fetchone()
        if not grievance:
            return None

        cur.execute(
            """
            SELECT id, suffix, category, sub_type, summary,
                   department_code AS department, urgency, confidence,
                   needs_review, status, priority_score, priority_breakdown,
                   sla_due_at, escalation_level, escalated_at,
                   related_task_id, created_at, routing_reason
            FROM tasks
            WHERE grievance_id = %s
            ORDER BY id
            """,
            (grievance["id"],),
        )
        tasks = [_enrich_task(t) for t in cur.fetchall()]

    attach_duplicate_details(conn, tasks)
    parents = {task.get("canonical_grievance_id") for task in tasks}
    grievance["duplicate_parent_public_id"] = tasks[0].get("parent_public_id") if tasks and len(parents) == 1 and grievance["id"] not in parents and None not in parents else None
    grievance["tasks"] = tasks
    grievance["departments"] = sorted({task["department"] for task in tasks if task.get("department")})
    return grievance


def get_review_queue(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Return grievances flagged with needs_review=true, sorted by highest task priority."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT g.id, g.public_id, g.masked_text, g.location_text, g.ward_id,
                   g.overall_confidence, g.status, g.needs_review, g.review_reason,
                   g.created_at,
                   COALESCE((SELECT MAX(t.priority_score) FROM tasks t WHERE t.grievance_id = g.id), 0) AS max_priority
            FROM grievances g
            WHERE g.needs_review = TRUE
            ORDER BY max_priority DESC, g.created_at DESC
            """
        )
        return list(cur.fetchall())


def _enrich_task(row: dict[str, Any]) -> dict[str, Any]:
    """Attach computed overdue flag and escalation_label to a task row."""
    row["overdue"] = is_overdue(row.get("sla_due_at"), row.get("status", "open"))
    row["escalation_label"] = escalation_label(row.get("escalation_level", 0))
    row["routing_role"] = "support" if row.get("related_task_id") else "primary"
    return row


def list_tasks(
    conn: psycopg.Connection,
    department: str | None = None,
    status: str | None = None,
    sort: str = "priority",
) -> list[dict[str, Any]]:
    """List tasks with optional department/status filters, sorted by priority_score DESC."""
    clauses: list[str] = []
    params: list[Any] = []
    if department:
        clauses.append("t.department_code = %s")
        params.append(department)
    if status:
        clauses.append("t.status = %s")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order_sql = (
        "ORDER BY t.created_at DESC"
        if sort == "newest"
        else "ORDER BY t.priority_score DESC NULLS LAST, t.created_at ASC"
    )

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT t.id, t.grievance_id, g.public_id, t.suffix, t.category,
                   t.sub_type, t.summary, t.department_code AS department,
                   t.urgency, t.confidence, t.needs_review, t.status,
                   t.cluster_id, t.priority_score, t.priority_breakdown, t.sla_due_at,
                   t.escalation_level, t.escalated_at, t.related_task_id,
                   t.created_at, t.routing_reason, g.location_text, g.district, g.location_resolution,
                   ST_Y(g.location::geometry) AS lat,
                   ST_X(g.location::geometry) AS lng
            FROM tasks t
            JOIN grievances g ON g.id = t.grievance_id
            {where_sql}
            {order_sql}
            """,
            tuple(params),
        )
        rows = list(cur.fetchall())
    return attach_duplicate_details(conn, [_enrich_task(r) for r in rows])


def get_task_by_id(conn: psycopg.Connection, task_id: int) -> dict[str, Any] | None:
    """Fetch a single task with priority breakdown, sla_due_at, overdue, and escalation label."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.id, t.grievance_id, g.public_id, t.suffix, t.category,
                   t.sub_type, t.summary, t.department_code AS department,
                   t.urgency, t.confidence, t.needs_review, t.status,
                   t.cluster_id, t.priority_score, t.priority_breakdown, t.sla_due_at,
                   t.escalation_level, t.escalated_at, t.related_task_id,
                   t.created_at, t.routing_reason, g.location_text, g.district, g.location_resolution,
                   ST_Y(g.location::geometry) AS lat,
                   ST_X(g.location::geometry) AS lng
            FROM tasks t
            JOIN grievances g ON g.id = t.grievance_id
            WHERE t.id = %s
            """,
            (task_id,),
        )
        row = cur.fetchone()
    return attach_duplicate_details(conn, [_enrich_task(row)])[0] if row else None


def get_task_escalations(
    conn: psycopg.Connection, task_id: int
) -> list[dict[str, Any]]:
    """Return escalation and referral history for a task."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, task_id, kind, from_level, to_level,
                   from_department, to_department, reason, actor, created_at
            FROM escalations
            WHERE task_id = %s
            ORDER BY created_at ASC, id ASC
            """,
            (task_id,),
        )
        return list(cur.fetchall())


def list_escalated_tasks(
    conn: psycopg.Connection, level: int | None = None
) -> list[dict[str, Any]]:
    """List tasks at escalation_level >= 1 (or exact level if provided), sorted by priority."""
    with conn.cursor() as cur:
        if level is not None:
            cur.execute(
                """
                SELECT t.id, t.grievance_id, g.public_id, t.suffix, t.category,
                       t.sub_type, t.summary, t.department_code AS department,
                       t.urgency, t.status, t.priority_score, t.priority_breakdown,
                       t.sla_due_at, t.escalation_level, t.escalated_at,
                       t.related_task_id, t.created_at
                FROM tasks t
                JOIN grievances g ON g.id = t.grievance_id
                WHERE t.escalation_level = %s
                ORDER BY t.priority_score DESC NULLS LAST, t.created_at ASC
                """,
                (level,),
            )
        else:
            cur.execute(
                """
                SELECT t.id, t.grievance_id, g.public_id, t.suffix, t.category,
                       t.sub_type, t.summary, t.department_code AS department,
                       t.urgency, t.status, t.priority_score, t.priority_breakdown,
                       t.sla_due_at, t.escalation_level, t.escalated_at,
                       t.related_task_id, t.created_at
                FROM tasks t
                JOIN grievances g ON g.id = t.grievance_id
                WHERE t.escalation_level >= 1
                ORDER BY t.priority_score DESC NULLS LAST, t.created_at ASC
                """
            )
        rows = list(cur.fetchall())
    return attach_duplicate_details(conn, [_enrich_task(r) for r in rows])


def get_department_stats(conn: psycopg.Connection) -> dict[str, Any]:
    """Return per-department SLA/status metrics and platform-wide clustering/routing impact."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.code AS department_code,
                   d.name AS department_name,
                   COUNT(t.id)::int AS total_tasks,
                   COUNT(t.id) FILTER (WHERE t.status != 'closed')::int AS open_count,
                   COUNT(t.id) FILTER (WHERE t.status = 'closed')::int AS closed_count,
                   COUNT(t.id) FILTER (WHERE t.status = 'reopened')::int AS reopened_count,
                   COUNT(t.id) FILTER (
                       WHERE t.status != 'closed'
                         AND t.sla_due_at IS NOT NULL
                         AND t.sla_due_at < now()
                   )::int AS overdue_count
            FROM departments d
            LEFT JOIN tasks t ON t.department_code = d.code
            GROUP BY d.code, d.name
            ORDER BY d.code
            """
        )
        dept_rows = list(cur.fetchall())

        departments = []
        for r in dept_rows:
            total = r["total_tasks"]
            reopen_rate = round((r["reopened_count"] / total) * 100.0, 1) if total else 0.0
            sla_adherence = (
                round(((total - r["overdue_count"]) / total) * 100.0, 1)
                if total
                else 100.0
            )
            departments.append(
                {
                    **r,
                    "reopen_rate_pct": reopen_rate,
                    "sla_adherence_pct": sla_adherence,
                }
            )

        cur.execute(
            """
            SELECT COUNT(*)::int AS total_complaints,
                   COUNT(*) FILTER (WHERE needs_review = FALSE)::int AS auto_routed,
                   COUNT(*) FILTER (WHERE needs_review = TRUE)::int AS sent_to_review
            FROM grievances
            """
        )
        g_stats = cur.fetchone()

        cur.execute(
            """
            SELECT COUNT(*)::int AS total_tasks,
                   COUNT(*) FILTER (WHERE cluster_id IS NULL)::int AS unclustered_tasks,
                   COUNT(DISTINCT cluster_id) FILTER (WHERE cluster_id IS NOT NULL)::int AS cluster_count
            FROM tasks
            """
        )
        t_stats = cur.fetchone()
        cur.execute("SELECT count(*) FILTER (WHERE duplicate_of_task_id IS NULL)::int AS parent_work_orders FROM tasks")
        parent_stats = cur.fetchone()

    total_tasks = t_stats["total_tasks"]
    work_orders = parent_stats["parent_work_orders"]
    reduction_pct = (
        round(((total_tasks - work_orders) / total_tasks) * 100.0, 1)
        if total_tasks
        else 0.0
    )

    return {
        "departments": departments,
        "impact": {
            "total_complaints": g_stats["total_complaints"],
            "total_tasks": total_tasks,
            "work_orders_after_clustering": work_orders,
            "duplicate_reduction_pct": reduction_pct,
            "auto_routed": g_stats["auto_routed"],
            "sent_to_review": g_stats["sent_to_review"],
        },
    }


def list_audit_log(
    conn: psycopg.Connection,
    entity: str | None = None,
    action: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Return recent audit_log entries filtered optionally by entity and action."""
    clauses: list[str] = []
    params: list[Any] = []
    if entity:
        clauses.append("entity = %s")
        params.append(entity)
    if action:
        clauses.append("action = %s")
        params.append(action)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 500)))

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT id, actor, action, entity, entity_id, detail, created_at
            FROM audit_log
            {where_sql}
            ORDER BY id DESC
            LIMIT %s
            """,
            tuple(params),
        )
        return list(cur.fetchall())


def reroute_task(
    conn: psycopg.Connection,
    task_id: int,
    department_code: str,
    officer: str,
) -> dict[str, Any] | None:
    """Reassign a task's department, clear review flags when resolved, and audit."""
    from app.resolution.service import group, lock_workflow, cancel_pending
    lock_workflow(conn)
    try:
        current, root_id, members = group(conn, task_id)
    except LookupError:
        return None
    if root_id != task_id:
        raise ValueError(f"Reroute parent task {root_id}; this report is a linked duplicate.")
    if current['status'] == 'closed':
        raise ValueError("Closed work must be reopened before rerouting.")
    cancel_pending(conn, root_id, 'responsible_department_changed', reopen=True)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT code FROM departments WHERE code = %s",
            (department_code,),
        )
        if not cur.fetchone():
            raise ValueError(f"Unknown department_code: {department_code}")

        cur.execute(
            """
            UPDATE tasks
            SET department_code = %s, needs_review = FALSE
            WHERE id = %s
            RETURNING id, grievance_id, suffix, category, department_code, urgency, needs_review, status
            """,
            (department_code, task_id),
        )
        task = cur.fetchone()
        if not task:
            return None
        cur.execute("UPDATE tasks SET department_code=%s WHERE duplicate_of_task_id=%s", (department_code, task_id))
        for member in members:
            if member['id'] != task_id:
                audit(conn, officer, 'duplicate_rerouted', 'task', str(member['id']), {'parent_task_id': task_id, 'department_code': department_code})

        cur.execute(
            """
            SELECT COUNT(*) AS pending
            FROM tasks
            WHERE grievance_id = %s
              AND (department_code IS NULL OR needs_review = TRUE)
            """,
            (task["grievance_id"],),
        )
        pending_tasks = cur.fetchone()["pending"]

        if pending_tasks == 0:
            cur.execute(
                """
                UPDATE grievances
                SET needs_review = FALSE,
                    review_reason = NULL,
                    updated_at = now()
                WHERE id = %s
                """,
                (task["grievance_id"],),
            )

    audit(
        conn,
        actor=officer,
        action="rerouted",
        entity="task",
        entity_id=str(task_id),
        detail={"department_code": department_code},
    )
    return task
