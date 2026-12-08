"""Transparent operational summaries and resolution estimates from stored records."""

from datetime import datetime, timezone, timedelta
from calendar import monthrange
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from app.core.config import settings


def estimate_resolution(task: dict, hours: list[float]) -> dict:
    """Use observed closure durations only with at least five comparable records."""
    clean = sorted(h for h in hours if 0 < h < 24 * 365)
    historical = None
    if len(clean) >= 5:
        historical = {
            "median_hours": round(median(clean), 1),
            "lower_hours": round(clean[int((len(clean) - 1) * .25)], 1),
            "upper_hours": round(clean[int((len(clean) - 1) * .75)], 1),
            "label": "Observed middle 50% of comparable verified closures; not a guarantee",
        }
    return {"sla_due_at": task.get("sla_due_at"), "sla_hours": settings.sla_hours.get(task["urgency"], 168),
            "sample_count": len(clean), "historical": historical,
            "basis": "Comparable verified closures" if historical else "Configured SLA target; insufficient verified closure history"}


def task_estimate(conn, task_id: int) -> dict | None:
    with conn.cursor() as cur:
        cur.execute("SELECT id, category, department_code, urgency, sla_due_at FROM tasks WHERE id = %s", (task_id,))
        task = cur.fetchone()
        if not task:
            return None
        cur.execute("""
            SELECT EXTRACT(EPOCH FROM (t.resolved_at - t.created_at)) / 3600 AS hours
            FROM tasks t JOIN grievances g ON g.id = t.grievance_id
            WHERE t.category = %s AND t.department_code = %s AND t.urgency = %s
              AND t.status = 'closed' AND t.resolved_at > t.created_at
              AND g.channel NOT IN ('seed', 'demo')
              AND EXISTS (SELECT 1 FROM verifications v WHERE v.task_id = t.id AND v.outcome = 'approve')
            ORDER BY t.resolved_at DESC LIMIT 100
        """, (task["category"], task["department_code"], task["urgency"]))
        return estimate_resolution(task, [float(r["hours"]) for r in cur.fetchall()])


def overview(conn, district: str | None, category: str | None, days: int) -> dict:
    """One consistent task population powers KPIs, cohorts, trends, and backlog age."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT t.id, t.category, t.department_code, t.status, t.urgency, t.cluster_id,
                   t.created_at, t.resolved_at, t.sla_due_at, t.needs_review,
                   g.district, g.channel, g.public_id
            FROM tasks t JOIN grievances g ON g.id = t.grievance_id
            WHERE (%s::text IS NULL OR g.district = %s)
              AND (%s::text IS NULL OR t.category = %s)
        """, (district, district, category, category))
        rows = list(cur.fetchall())
        cur.execute("SELECT DISTINCT district FROM grievances WHERE district IS NOT NULL ORDER BY district")
        districts = [r["district"] for r in cur.fetchall()]
    now = datetime.now(timezone.utc)
    open_rows = [r for r in rows if r["status"] != "closed"]
    age = {"0–2 days": 0, "3–7 days": 0, "8–14 days": 0, "15+ days": 0}
    departments: dict[str, dict] = {}
    for row in rows:
        code = row["department_code"] or "Review"
        dep = departments.setdefault(code, {"department": code, "total": 0, "open": 0, "overdue": 0, "review": 0})
        dep["total"] += 1
        if row["status"] != "closed":
            dep["open"] += 1
            dep["overdue"] += int(bool(row["sla_due_at"] and row["sla_due_at"] < now))
            dep["review"] += int(row["needs_review"])
            days_old = (now - row["created_at"]).total_seconds() / 86400
            age["0–2 days" if days_old < 3 else "3–7 days" if days_old < 8 else "8–14 days" if days_old < 15 else "15+ days"] += 1
    trend = []
    local_zone = ZoneInfo("Asia/Kolkata")
    for offset in range(days - 1, -1, -1):
        day = (now.astimezone(local_zone) - timedelta(days=offset)).date()
        trend.append({"date": day.isoformat(),
            "received": sum(r["created_at"].astimezone(local_zone).date() == day for r in rows),
            "resolved": sum(bool(r["resolved_at"] and r["resolved_at"].astimezone(local_zone).date() == day) for r in rows)})
    spikes = []
    for cat in sorted({r["category"] for r in rows}):
        recent = sum(r["category"] == cat and 0 <= (now - r["created_at"]).days < 7 for r in rows)
        previous = sum(r["category"] == cat and 7 <= (now - r["created_at"]).days < 14 for r in rows)
        if recent >= 3 and (previous == 0 or recent >= previous * 1.5):
            spikes.append({"category": cat, "recent": recent, "previous": previous,
                "change_percent": round((recent - previous) / previous * 100) if previous else None})
    seasonal = seasonal_context(rows, now)
    return {"total": len(rows), "open": len(open_rows), "closed": len(rows) - len(open_rows),
            "overdue": sum(d["overdue"] for d in departments.values()),
            "review": sum(r["needs_review"] for r in open_rows),
            "linked": sum(r["cluster_id"] is not None for r in rows),
            "districts": districts, "departments": list(departments.values()),
            "backlog_age": [{"label": k, "count": v} for k, v in age.items()],
            "trend": trend, "spikes": spikes, "seasonal": seasonal, "generated_at": now,
            "baseline": "Last 7 days compared with previous 7 days; not seasonal forecasting",
            "data_note": "Includes development/demo records. Closure trends use newly recorded closure timestamps; older closures may be absent."}


def seasonal_context(rows: list[dict], now: datetime) -> dict:
    """Compare equal month-to-date windows only when a prior-year cohort exists."""
    local = now.astimezone(ZoneInfo("Asia/Kolkata"))
    elapsed_days = min(local.day, monthrange(local.year - 1, local.month)[1])
    comparisons = []
    for category in sorted({row["category"] for row in rows}):
        dates = [row["created_at"].astimezone(local.tzinfo).date() for row in rows if row["category"] == category]
        current = sum(d.year == local.year and d.month == local.month and d.day <= elapsed_days for d in dates)
        previous = sum(d.year == local.year - 1 and d.month == local.month and d.day <= elapsed_days for d in dates)
        if previous >= 5:
            comparisons.append({"category": category, "current": current, "previous": previous,
                                "change_percent": round((current - previous) / previous * 100)})
    return {"available": bool(comparisons), "comparisons": comparisons,
            "baseline": f"First {elapsed_days} days of month {local.month}: {local.year} versus {local.year - 1}",
            "note": "Descriptive year-over-year comparison, not a forecast or proof of seasonality. Requires at least 5 prior-year tasks per category."}
