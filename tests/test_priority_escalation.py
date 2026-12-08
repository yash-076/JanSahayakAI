"""Tests for deterministic priority scoring, SLA deadlines, auto/manual escalation, and referrals."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient

from app.main import app
from app.routing.escalation import auto_escalate, close_task, escalate_up, refer_to_department
from app.routing.priority import compute_priority, is_overdue, refresh_all, sla_due


class _FakePrioCursor:
    """In-memory cursor for priority, escalation, referral, and task endpoints."""

    def __init__(self, db: "_FakePrioDB") -> None:
        self._db = db
        self._one: dict[str, Any] | None = None
        self._many: list[dict[str, Any]] = []

    def __enter__(self) -> "_FakePrioCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split())
        self._one = None
        self._many = []

        if q.startswith("SELECT t.id, t.urgency, t.category, t.cluster_id"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                g = next((x for x in self._db.grievances if x["id"] == t["grievance_id"]), {})
                self._one = {**t, "ward_id": g.get("ward_id")}
        elif q.startswith("SELECT COUNT(*) AS cnt FROM tasks WHERE cluster_id = %s"):
            cid = params[0]
            self._one = {"cnt": sum(1 for t in self._db.tasks if t.get("cluster_id") == cid)}
        elif q.startswith("SELECT 1 FROM root_cause_alerts"):
            self._one = {"ok": 1} if self._db.recurring else None
        elif q.startswith("UPDATE tasks SET priority_score"):
            score, breakdown, sla, tid = params
            t = next((x for x in self._db.tasks if x["id"] == tid), None)
            if t:
                t["priority_score"] = score
                t["priority_breakdown"] = breakdown.obj
                if t["sla_due_at"] is None:
                    t["sla_due_at"] = sla
                self._one = {
                    "id": tid,
                    "priority_score": t["priority_score"],
                    "priority_breakdown": t["priority_breakdown"],
                    "sla_due_at": t["sla_due_at"],
                    "escalation_level": t["escalation_level"],
                }
        elif q.startswith("SELECT id, urgency, status, created_at, sla_due_at, escalation_level FROM tasks WHERE status != 'closed'"):
            self._many = [dict(t) for t in self._db.tasks if t["status"] != "closed"]
        elif q.startswith("UPDATE tasks SET escalation_level = %s, escalated_at = %s WHERE id = %s"):
            level, esc_at, tid = params
            t = next((x for x in self._db.tasks if x["id"] == tid), None)
            if t:
                t["escalation_level"] = level
                t["escalated_at"] = esc_at
        elif q.startswith("SELECT id, grievance_id, escalation_level, status FROM tasks WHERE id = %s"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            self._one = dict(t) if t else None
        elif q.startswith("UPDATE tasks SET escalation_level = %s, escalated_at = now()"):
            level, mark_review, tid = params
            t = next((x for x in self._db.tasks if x["id"] == tid), None)
            if t:
                t["escalation_level"] = level
                t["escalated_at"] = datetime.now(timezone.utc)
                if mark_review:
                    t["needs_review"] = True
        elif q.startswith("UPDATE grievances SET needs_review = TRUE"):
            gid = params[0]
            g = next((x for x in self._db.grievances if x["id"] == gid), None)
            if g:
                g["needs_review"] = True
        elif q.startswith("SELECT * FROM tasks WHERE id = %s"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            self._one = dict(t) if t else None
        elif q.startswith("SELECT id, status FROM grievances WHERE id = %s"):
            self._one = next((dict(g) for g in self._db.grievances if g["id"] == params[0]), None)
        elif q.startswith("SELECT * FROM tasks WHERE related_task_id = %s"):
            self._one = next((dict(t) for t in self._db.tasks if t.get("related_task_id") == params[0] and t["department_code"] == params[1] and t["status"] != "closed"), None)
        elif q.startswith("SELECT suffix FROM tasks WHERE grievance_id = %s"):
            self._many = [{"suffix": t["suffix"]} for t in self._db.tasks if t["grievance_id"] == params[0]]
        elif q.startswith("UPDATE tasks SET routing_reason = %s"):
            next(t for t in self._db.tasks if t["id"] == params[1])["routing_reason"] = params[0]
        elif q.startswith("SELECT code FROM departments WHERE code = %s"):
            self._one = {"code": params[0]} if params[0] in self._db.departments else None
        elif q.startswith("SELECT COUNT(*) AS cnt FROM tasks WHERE grievance_id = %s"):
            gid = params[0]
            self._one = {"cnt": sum(1 for t in self._db.tasks if t["grievance_id"] == gid)}
        elif q.startswith("INSERT INTO tasks"):
            tid = len(self._db.tasks) + 1
            (
                grievance_id,
                suffix,
                title,
                description,
                category,
                sub_type,
                summary,
                department_code,
                urgency,
                confidence,
                related_task_id,
            ) = params
            row = {
                "id": tid,
                "grievance_id": grievance_id,
                "suffix": suffix,
                "title": title,
                "description": description,
                "category": category,
                "sub_type": sub_type,
                "summary": summary,
                "department_code": department_code,
                "urgency": urgency,
                "confidence": confidence,
                "needs_review": False,
                "cluster_id": None,
                "status": "open",
                "priority_score": 0.0,
                "priority_breakdown": {},
                "sla_due_at": None,
                "escalation_level": 0,
                "escalated_at": None,
                "related_task_id": related_task_id,
                "created_at": datetime.now(timezone.utc),
            }
            self._db.tasks.append(row)
            self._one = dict(row)
        elif q.startswith("INSERT INTO escalations"):
            eid = len(self._db.escalations) + 1
            if "from_level, to_level" in q:
                if "'auto'" in q:
                    task_id, from_lvl, to_lvl, reason = params
                    row = {
                        "id": eid,
                        "task_id": task_id,
                        "kind": "auto",
                        "from_level": from_lvl,
                        "to_level": to_lvl,
                        "from_department": None,
                        "to_department": None,
                        "reason": reason,
                        "actor": "system",
                        "created_at": datetime.now(timezone.utc),
                    }
                else:
                    task_id, from_lvl, to_lvl, reason, actor = params
                    row = {
                        "id": eid,
                        "task_id": task_id,
                        "kind": "manual_up",
                        "from_level": from_lvl,
                        "to_level": to_lvl,
                        "from_department": None,
                        "to_department": None,
                        "reason": reason,
                        "actor": actor,
                        "created_at": datetime.now(timezone.utc),
                    }
            else:
                task_id, kind, from_dept, to_dept, reason, actor = params
                row = {
                    "id": eid,
                    "task_id": task_id,
                    "kind": kind,
                    "from_level": None,
                    "to_level": None,
                    "from_department": from_dept,
                    "to_department": to_dept,
                    "reason": reason,
                    "actor": actor,
                    "created_at": datetime.now(timezone.utc),
                }
            self._db.escalations.append(row)
        elif q.startswith("INSERT INTO audit_log"):
            actor, action, entity, entity_id, detail = params
            self._db.audit_log.append(
                {
                    "actor": actor,
                    "action": action,
                    "entity": entity,
                    "entity_id": entity_id,
                    "detail": detail.obj,
                }
            )
        elif q.startswith("UPDATE tasks SET status = 'closed'"):
            tid = params[0]
            t = next((x for x in self._db.tasks if x["id"] == tid), None)
            if t:
                t["status"] = "closed"
                self._one = {"id": tid, "grievance_id": t["grievance_id"], "status": "closed"}
        elif q.startswith("SELECT COUNT(*) AS remaining FROM tasks"):
            gid = params[0]
            rem = sum(
                1 for t in self._db.tasks if t["grievance_id"] == gid and t["status"] != "closed"
            )
            self._one = {"remaining": rem}
        elif q.startswith("UPDATE grievances SET status = 'closed'"):
            gid = params[0]
            g = next((x for x in self._db.grievances if x["id"] == gid), None)
            if g:
                g["status"] = "closed"
        elif "FROM tasks t JOIN grievances g ON g.id = t.grievance_id WHERE t.id = %s" in q:
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                g = next((x for x in self._db.grievances if x["id"] == t["grievance_id"]), {})
                self._one = {**t, "public_id": g.get("public_id"), "department": t["department_code"]}
        elif "FROM tasks t JOIN grievances g ON g.id = t.grievance_id WHERE t.escalation_level" in q:
            rows = [
                {**t, "public_id": "JS-1000", "department": t["department_code"]}
                for t in self._db.tasks
                if (t["escalation_level"] == params[0] if params else t["escalation_level"] >= 1)
            ]
            self._many = sorted(rows, key=lambda r: r["priority_score"], reverse=True)
        elif "FROM tasks t JOIN grievances g ON g.id = t.grievance_id" in q:
            rows = [
                {**t, "public_id": "JS-1000", "department": t["department_code"]}
                for t in self._db.tasks
            ]
            self._many = sorted(rows, key=lambda r: r["priority_score"], reverse=True)
        elif "FROM escalations WHERE task_id = %s" in q:
            self._many = [dict(e) for e in self._db.escalations if e["task_id"] == params[0]]

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _FakePrioConn:
    def __init__(self, db: "_FakePrioDB") -> None:
        self._db = db

    def cursor(self) -> _FakePrioCursor:
        return _FakePrioCursor(self._db)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _FakePrioDB:
    def __init__(self) -> None:
        self.departments = {"PWD", "MC", "ELEC", "WATER"}
        self.recurring = False
        self.grievances: list[dict[str, Any]] = [
            {"id": 1, "public_id": "JS-1000", "ward_id": 1, "status": "open", "needs_review": False}
        ]
        self.tasks: list[dict[str, Any]] = []
        self.escalations: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []

    def add_task(
        self,
        *,
        urgency: str = "normal",
        department: str = "PWD",
        created_at: datetime | None = None,
        status: str = "open",
        escalation_level: int = 0,
    ) -> dict[str, Any]:
        tid = len(self.tasks) + 1
        ca = created_at or datetime.now(timezone.utc)
        t = {
            "id": tid,
            "grievance_id": 1,
            "suffix": chr(ord("A") + tid - 1),
            "title": "Road pothole",
            "description": "Deep pothole",
            "category": "pothole",
            "sub_type": "deep_pothole",
            "summary": "Deep pothole",
            "department_code": department,
            "urgency": urgency,
            "confidence": 0.9,
            "needs_review": False,
            "cluster_id": None,
            "status": status,
            "priority_score": 0.0,
            "priority_breakdown": {},
            "sla_due_at": sla_due(ca, urgency),
            "escalation_level": escalation_level,
            "escalated_at": None,
            "related_task_id": None,
            "created_at": ca,
        }
        self.tasks.append(t)
        return t

    @contextmanager
    def connect(self):
        yield _FakePrioConn(self)


def test_compute_priority_components_and_invariants() -> None:
    """Verify urgency ordering, cluster bonus, age cap, recurrence bonus, and breakdown sum."""
    s_crit, b_crit = compute_priority("critical", 1, 0, False)
    s_high, _ = compute_priority("high", 1, 0, False)
    s_norm, _ = compute_priority("normal", 1, 0, False)
    assert s_crit > s_high > s_norm
    assert sum(b_crit.values()) == s_crit

    # 15-task cluster vs standalone
    s_cluster, b_cluster = compute_priority("normal", 15, 0, False)
    assert s_cluster > s_norm
    assert b_cluster["cluster_bonus"] == 5.0  # capped at 10 * 0.5

    # Age raises score up to 14-day cap
    s_d5, _ = compute_priority("normal", 1, 5, False)
    s_d14, _ = compute_priority("normal", 1, 14, False)
    s_d30, _ = compute_priority("normal", 1, 30, False)
    assert s_d14 > s_d5 > s_norm
    assert s_d30 == s_d14

    # Recurring task gets +3
    s_rec, b_rec = compute_priority("normal", 1, 0, True)
    assert s_rec - s_norm == 3.0
    assert b_rec["recurrence_bonus"] == 3.0


def test_sla_due_and_overdue_flag() -> None:
    """sla_due_at matches urgency table; overdue is True only past deadline and False when closed."""
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    assert sla_due(t0, "critical") == t0 + timedelta(hours=24)
    assert sla_due(t0, "high") == t0 + timedelta(hours=72)
    assert sla_due(t0, "normal") == t0 + timedelta(hours=168)
    assert sla_due(t0, "low") == t0 + timedelta(hours=336)

    due = sla_due(t0, "critical")
    assert is_overdue(due, "open", now=t0 + timedelta(hours=23)) is False
    assert is_overdue(due, "open", now=t0 + timedelta(hours=25)) is True
    assert is_overdue(due, "closed", now=t0 + timedelta(hours=25)) is False


def test_auto_escalate_multiples_idempotency_and_closed() -> None:
    """1.2x->L1 (idempotent), 2.1x->L2, 3.5x->L3, never downward, closed never escalates."""
    db = _FakePrioDB()
    conn = _FakePrioConn(db)
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)

    # critical SLA = 24h
    t1 = db.add_task(urgency="critical", created_at=t0)
    t_closed = db.add_task(urgency="critical", created_at=t0, status="closed")

    # 1.2x past SLA -> level 1
    assert auto_escalate(conn, t1, now=t0 + timedelta(hours=28.8)) is True
    assert t1["escalation_level"] == 1
    assert t1["priority_breakdown"]["overdue_bonus"] == 5.0
    # Second refresh at 1.2x adds nothing
    assert auto_escalate(conn, t1, now=t0 + timedelta(hours=28.8)) is False
    assert len(db.escalations) == 1

    # 2.1x past SLA -> level 2 (replaces, does not add)
    assert auto_escalate(conn, t1, now=t0 + timedelta(hours=50.4)) is True
    assert t1["escalation_level"] == 2
    assert t1["priority_breakdown"]["overdue_bonus"] == 8.0

    # 3.5x past SLA -> level 3
    assert auto_escalate(conn, t1, now=t0 + timedelta(hours=84.0)) is True
    assert t1["escalation_level"] == 3
    assert t1["priority_breakdown"]["overdue_bonus"] == 12.0

    # Never downward
    assert auto_escalate(conn, t1, now=t0 + timedelta(hours=30.0)) is False
    assert t1["escalation_level"] == 3

    # Closed task never escalates
    assert auto_escalate(conn, t_closed, now=t0 + timedelta(hours=100.0)) is False
    assert t_closed["escalation_level"] == 0


def test_manual_escalate_referral_and_endpoints(monkeypatch) -> None:
    """Manual escalate_up, refer_to_department, parent close rule, and API endpoints."""
    db = _FakePrioDB()
    monkeypatch.setattr("app.routing.router.get_conn", db.connect)
    conn = _FakePrioConn(db)

    t0 = datetime.now(timezone.utc) - timedelta(hours=30)
    t_orig = db.add_task(urgency="critical", department="PWD", created_at=t0)
    refresh_all(conn)

    client = TestClient(app)

    # Empty reason is rejected at request validation
    bad_esc = client.post(
        f"/tasks/{t_orig['id']}/escalate", json={"officer": "ravi", "reason": "  "}
    )
    assert bad_esc.status_code == 422

    # Valid escalate_up from L1 -> L2 -> L3 -> cap error
    r_esc2 = client.post(
        f"/tasks/{t_orig['id']}/escalate",
        json={"officer": "ravi", "reason": "No field crew available"},
    )
    assert r_esc2.status_code == 200
    assert r_esc2.json()["escalation_level"] == 2
    assert r_esc2.json()["escalation_label"] == "District admin"

    r_esc3 = client.post(
        f"/tasks/{t_orig['id']}/escalate",
        json={"officer": "ravi", "reason": "Critical safety hazard"},
    )
    assert r_esc3.status_code == 200
    assert r_esc3.json()["escalation_level"] == 3
    assert db.grievances[0]["needs_review"] is True

    r_cap = client.post(
        f"/tasks/{t_orig['id']}/escalate",
        json={"officer": "ravi", "reason": "Cannot go higher"},
    )
    assert r_cap.status_code == 400

    # Refer to WATER department
    r_ref = client.post(
        f"/tasks/{t_orig['id']}/refer",
        json={
            "officer": "ravi",
            "to_department_code": "WATER",
            "reason": "Leaking water main under pothole",
        },
    )
    assert r_ref.status_code == 200
    assist = r_ref.json()
    assert assist["department_code"] == "WATER"
    assert assist["related_task_id"] == t_orig["id"]
    assert "Assist request:" in assist["summary"]
    assert t_orig["status"] == "open"

    # Parent closes only when BOTH original and assist task are closed
    c1 = close_task(conn, t_orig["id"], actor="officer:ravi")
    assert c1["parent_closed"] is False
    assert db.grievances[0]["status"] == "open"

    c2 = close_task(conn, assist["id"], actor="officer:water_1")
    assert c2["parent_closed"] is True
    assert db.grievances[0]["status"] == "closed"

    # Check GET /tasks, GET /tasks/{id}, GET /tasks/{id}/escalations, GET /escalated
    assert client.get("/tasks").status_code == 200
    assert client.get(f"/tasks/{t_orig['id']}").json()["escalation_label"] == "Field audit"
    hist = client.get(f"/tasks/{t_orig['id']}/escalations").json()
    assert len(hist) >= 3
    assert client.get("/escalated?level=3").json()[0]["id"] == t_orig["id"]

    # Every escalation wrote an escalations row and an audit_log entry
    assert any(a["action"] == "manual_escalated" for a in db.audit_log)
    assert any(a["action"] == "referred" for a in db.audit_log)


def test_multi_department_referrals_and_selected_authority(monkeypatch):
    """One reference, distinct desks, idempotent repeats and strictly upward escalation."""
    db = _FakePrioDB()
    monkeypatch.setattr("app.routing.router.get_conn", db.connect)
    original = db.add_task(department="WATER")
    client = TestClient(app)
    payload = {"officer": "district_officer", "department_codes": ["PWD", "ELEC", "PWD"],
               "reason": "Road washed away; exposed electrical cable needs inspection"}
    result = client.post(f"/tasks/{original['id']}/refer-many", json=payload)
    assert result.status_code == 200, result.text
    data = result.json()
    assert (data["created"], data["reused"]) == (2, 0)
    assert {t["department_code"] for t in data["tasks"]} == {"PWD", "ELEC"}
    assert {t["related_task_id"] for t in data["tasks"]} == {original["id"]}
    assert {t["grievance_id"] for t in data["tasks"]} == {original["grievance_id"]}
    repeated = client.post(f"/tasks/{original['id']}/refer-many", json=payload).json()
    assert (repeated["created"], repeated["reused"]) == (0, 2)
    assert len(db.tasks) == 3
    assert len({t["suffix"] for t in db.tasks}) == 3
    assert original["department_code"] == "WATER"
    assert original["status"] == "open"
    upward = client.post(f"/tasks/{original['id']}/escalate", json={"officer":"district_officer", "reason":"Needs district coordination", "target_level":2})
    assert upward.status_code == 200
    assert upward.json()["escalation_label"] == "District admin"
    for level in [1, 2]:
        assert client.post(f"/tasks/{original['id']}/escalate", json={"officer":"district_officer", "reason":"No downgrade", "target_level":level}).status_code == 400
    assert any(event["action"] == "referral_reused" for event in db.audit_log)
    conn = _FakePrioConn(db)
    assert not close_task(conn, original["id"], "test")["parent_closed"]
    for index, task in enumerate(data["tasks"]):
        assert close_task(conn, task["id"], "test")["parent_closed"] == (index == 1)
    assert client.post(f"/tasks/{original['id']}/escalate", json={"officer":"district_officer", "reason":"Already closed", "target_level":3}).status_code == 400
    assert client.post(f"/tasks/{original['id']}/refer-many", json=payload).status_code == 400
