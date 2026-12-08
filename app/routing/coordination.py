"""Evidence-grounded multi-department planning and transactional referrals."""

import unicodedata
from typing import Callable

from app.core.config import settings
from app.core.db import audit
from app.intake.masking import mask_pii
from app.routing.priority import recompute_priority


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def build_support_plan(extraction, masked_text: str, resolve_department: Callable) -> dict:
    """Only supported, confident actions can fan out automatically to configured desks."""
    actions, review_indexes, reasons = [], set(), {}
    primary_responsibilities = {(issue.category.value, resolve_department(issue.category.value)) for issue in extraction.issues}
    for index, issue in enumerate(extraction.issues):
        primary = resolve_department(issue.category.value)
        notes = [issue.routing_reason] if issue.routing_reason else []
        seen = {}
        for support in issue.supporting_actions:
            department = resolve_department(support.category.value)
            grounded = bool(support.evidence.strip()) and normalized(support.evidence) in normalized(masked_text)
            confident = min(support.confidence, issue.confidence, extraction.overall_confidence) >= settings.review_threshold
            if not department or not grounded or not confident:
                review_indexes.add(index)
                notes.append(f"Officer review required for proposed {support.category.value} support: {support.reason}")
                continue
            notes.append(f"{department}: {support.summary} — {support.reason}")
            if department == primary or (support.category.value, department) in primary_responsibilities:
                continue
            if department in seen:
                seen[department]["summary"] += "; " + support.summary
                seen[department]["reason"] += "; " + support.reason
                seen[department]["confidence"] = min(seen[department]["confidence"], support.confidence)
                continue
            action = {"issue_index": index, "department": department, "category": support.category.value,
                            "summary": support.summary, "reason": support.reason, "confidence": support.confidence,
                            "evidence": support.evidence}
            actions.append(action)
            seen[department] = action
        if notes:
            reasons[index] = "\n".join(notes)
    return {"actions": actions, "review_indexes": review_indexes, "reasons": reasons}


def next_suffix(used: set[str]) -> str:
    index = 0
    while True:
        suffix = chr(65 + index) if index < 26 else f"T{index + 1}"
        if suffix not in used:
            return suffix
        index += 1


def refer_work(conn, task_id: int, officer: str, department: str, reason: str,
               *, category: str | None = None, summary: str | None = None,
               confidence: float | None = None, automated: bool = False,
               compute_priority: bool = True) -> dict:
    """Serialize a complaint's task allocation and reuse active duplicate referrals."""
    if not officer.strip() or not reason.strip():
        raise ValueError("Acting authority and a reason are required")
    clean_reason, _ = mask_pii(reason.strip())
    actor = "system" if automated else f"officer:{officer.strip()}"
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM tasks WHERE id = %s", (task_id,))
        original = cur.fetchone()
        if not original:
            raise LookupError("Task not found")
        # Parent first: different source tasks in one complaint must share a suffix lock.
        cur.execute("SELECT id, status FROM grievances WHERE id = %s FOR UPDATE", (original["grievance_id"],))
        parent = cur.fetchone()
        if not parent:
            raise LookupError("Complaint not found")
        cur.execute("SELECT * FROM tasks WHERE id = %s FOR UPDATE", (task_id,))
        original = cur.fetchone()
        if not original or original["status"] == "closed" or parent["status"] == "closed":
            raise ValueError("Closed work cannot be referred. Reopen it through citizen verification first.")
        cur.execute("SELECT code FROM departments WHERE code = %s", (department,))
        if not cur.fetchone():
            raise ValueError(f"Unknown department_code: {department}")
        if department == original["department_code"]:
            raise ValueError("Select a department different from the current desk")
        cur.execute("SELECT * FROM tasks WHERE related_task_id = %s AND department_code = %s AND status != 'closed' ORDER BY id LIMIT 1", (task_id, department))
        existing = cur.fetchone()
        if existing:
            audit(conn, actor, "referral_reused", "task", str(task_id), {"assist_task_id": existing["id"], "to_department": department, "reason": clean_reason})
            return {**existing, "existing": True, "routing_role": "support"}
        cur.execute("SELECT suffix FROM tasks WHERE grievance_id = %s", (original["grievance_id"],))
        suffix = next_suffix({row["suffix"] for row in cur.fetchall()})
        work_summary, _ = mask_pii(summary or f"Assist request: {original.get('summary') or original.get('description') or clean_reason}")
        work_category = category or original["category"]
        cur.execute("""
            INSERT INTO tasks (grievance_id, suffix, title, description, category,
                sub_type, summary, department_code, urgency, confidence, needs_review, related_task_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, FALSE, %s)
            RETURNING id, grievance_id, suffix, category, department_code, urgency, related_task_id, escalation_level, status
        """, (original["grievance_id"], suffix, f"Coordinated work: {work_category}", work_summary, work_category,
              work_category if category else original.get("sub_type"), work_summary, department, original["urgency"],
              confidence if confidence is not None else original.get("confidence"), task_id))
        task = cur.fetchone()
        cur.execute("UPDATE tasks SET routing_reason = %s WHERE id = %s", (clean_reason, task["id"]))
        cur.execute("""
            INSERT INTO escalations (task_id, kind, from_department, to_department, reason, actor)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (task_id, "auto_route" if automated else "referral", original["department_code"], department, clean_reason, actor))
    audit(conn, actor, "auto_department_routed" if automated else "referred", "task", str(task_id),
          {"assist_task_id": task["id"], "from_department": original["department_code"], "to_department": department, "reason": clean_reason})
    if compute_priority:
        task.update(recompute_priority(conn, task["id"]))
    return {**task, "existing": False, "routing_role": "support", "routing_reason": clean_reason}


def refer_many(conn, task_id: int, officer: str, departments: list[str], reason: str) -> dict:
    """All selected referrals commit together through the route transaction."""
    codes = list(dict.fromkeys(departments))
    if not codes:
        raise ValueError("Select at least one additional department")
    tasks = [refer_work(conn, task_id, officer, code, reason) for code in codes]
    return {"source_task_id": task_id, "tasks": tasks,
            "created": sum(not task["existing"] for task in tasks), "reused": sum(task["existing"] for task in tasks)}
