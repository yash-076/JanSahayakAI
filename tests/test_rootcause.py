"""Tests for Phase 4: recurrence detection, AI hypothesis drafting, and officer decisions."""

import math
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.llm import register_mock
from app.main import app
from app.rootcause.hypothesis import RootCauseHypothesis


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class _FakeRootCauseCursor:
    """In-memory cursor for repairs, tasks, grievances, root_cause_alerts, and audit_log."""

    def __init__(self, db: "_FakeRootCauseDB") -> None:
        self._db = db
        self._one: dict[str, Any] | None = None
        self._many: list[dict[str, Any]] = []

    def __enter__(self) -> "_FakeRootCauseCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split())
        self._one = None
        self._many = []

        if q.startswith("SELECT r.id AS repair_id"):
            window_days, radius_m = params
            matches = []
            for r in self._db.repairs:
                r_lat, r_lng = r["location"]
                r_time = r["repaired_at"]
                for t in self._db.tasks:
                    if t["category"] != r["category"]:
                        continue
                    if not (r_time < t["created_at"] <= r_time + timedelta(days=window_days)):
                        continue
                    g = next(x for x in self._db.grievances if x["id"] == t["grievance_id"])
                    if g.get("location") is None:
                        continue
                    g_lat, g_lng = g["location"]
                    if _haversine_m(r_lat, r_lng, g_lat, g_lng) <= radius_m:
                        matches.append(
                            {
                                "repair_id": r["id"],
                                "asset_ref": r["asset_ref"],
                                "category": r["category"],
                                "location": r["location"],
                                "repaired_at": r_time,
                                "task_id": t["id"],
                                "grievance_id": t["grievance_id"],
                                "urgency": t["urgency"],
                                "summary": t["summary"],
                                "task_status": t["status"],
                                "ward_id": g["ward_id"],
                            }
                        )
            self._many = matches
        elif q.startswith("WITH ward_counts AS"):
            self._many = []
        elif q.startswith("INSERT INTO root_cause_alerts"):
            (
                ward_id,
                category,
                asset_ref,
                score,
                summary,
                hypothesis,
                recommendation,
                caveats,
                confidence,
                location,
                evidence_summary,
            ) = params
            existing = next(
                (
                    a
                    for a in self._db.alerts
                    if a["asset_ref"] == asset_ref and a["category"] == category
                ),
                None,
            )
            if existing:
                existing.update(
                    {
                        "ward_id": ward_id,
                        "score": score,
                        "summary": summary,
                        "hypothesis": hypothesis,
                        "recommendation": recommendation,
                        "caveats": caveats,
                        "confidence": confidence,
                        "evidence_summary": evidence_summary.obj,
                    }
                )
                self._one = dict(existing)
            else:
                aid = len(self._db.alerts) + 1
                row = {
                    "id": aid,
                    "ward_id": ward_id,
                    "category": category,
                    "asset_ref": asset_ref,
                    "score": score,
                    "summary": summary,
                    "hypothesis": hypothesis,
                    "recommendation": recommendation,
                    "caveats": caveats,
                    "confidence": confidence,
                    "location": location,
                    "evidence_summary": evidence_summary.obj,
                    "status": "pending",
                    "decided_by": None,
                    "decision_note": None,
                    "decided_at": None,
                    "created_at": datetime.now(timezone.utc),
                }
                self._db.alerts.append(row)
                self._one = dict(row)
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
        elif q.startswith("SELECT t.id, t.urgency, t.category, t.cluster_id"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                g = next((x for x in self._db.grievances if x["id"] == t["grievance_id"]), {})
                self._one = {**t, "ward_id": g.get("ward_id")}
        elif q.startswith("SELECT 1 FROM root_cause_alerts"):
            ward_id, category = params[-2], params[-1]
            found = any(
                a["status"] in ("pending", "accepted")
                and a["ward_id"] == ward_id
                and a["category"] == category
                for a in self._db.alerts
            )
            self._one = {"ok": 1} if found else None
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
        elif "FROM root_cause_alerts" in q and q.startswith("SELECT id, ward_id"):
            if "WHERE status = %s" in q:
                rows = [dict(a) for a in self._db.alerts if a["status"] == params[0]]
            else:
                rows = [dict(a) for a in self._db.alerts]
            self._many = sorted(rows, key=lambda r: r["score"], reverse=True)
        elif q.startswith("UPDATE root_cause_alerts"):
            new_status, actor, note, aid = params
            a = next((x for x in self._db.alerts if x["id"] == aid), None)
            if a:
                a["status"] = new_status
                a["decided_by"] = actor
                a["decision_note"] = note
                a["decided_at"] = datetime.now(timezone.utc)
                self._one = dict(a)
        elif q.startswith("SELECT t.id FROM tasks t JOIN grievances g ON g.id = t.grievance_id"):
            cat, _w1, wid = params
            self._many = [
                {"id": t["id"]}
                for t in self._db.tasks
                if t["status"] != "closed"
                and t["category"] == cat
                and (
                    wid is None
                    or next(x for x in self._db.grievances if x["id"] == t["grievance_id"])["ward_id"] == wid
                )
            ]

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _FakeRootCauseConn:
    def __init__(self, db: "_FakeRootCauseDB") -> None:
        self._db = db

    def cursor(self) -> _FakeRootCauseCursor:
        return _FakeRootCauseCursor(self._db)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _FakeRootCauseDB:
    def __init__(self) -> None:
        self.repairs: list[dict[str, Any]] = []
        self.grievances: list[dict[str, Any]] = []
        self.tasks: list[dict[str, Any]] = []
        self.alerts: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []

    @contextmanager
    def connect(self):
        yield _FakeRootCauseConn(self)


def test_repeat_repair_road_flagged_clean_road_ignored_and_decisions_logged(
    monkeypatch,
) -> None:
    """Seeded road with 3 repairs + followups is flagged; 1-repair road is ignored; accept/reject audited."""
    db = _FakeRootCauseDB()
    monkeypatch.setattr("app.rootcause.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")

    register_mock(
        RootCauseHypothesis,
        lambda _p: RootCauseHypothesis(
            probable_cause="Sub-base waterlogging causing repeated asphalt failure",
            recommendation="Permanent drainage and sub-base engineering review",
            confidence=0.82,
            caveats="Requires core sample inspection on site.",
        ),
    )

    now = datetime.now(timezone.utc)
    # Seeded repeat-repair road: Road-NH24 (ward 1) with 3 repairs each followed by a complaint
    nh24_loc = (26.8500, 80.9500)
    for idx, days_ago in enumerate([90, 60, 20], start=1):
        r_time = now - timedelta(days=days_ago)
        db.repairs.append(
            {
                "id": idx,
                "asset_ref": "Road-NH24",
                "category": "pothole",
                "location": nh24_loc,
                "repaired_at": r_time,
            }
        )
        gid = len(db.grievances) + 1
        db.grievances.append(
            {"id": gid, "ward_id": 1, "location": (26.8501, 80.9501)}
        )
        db.tasks.append(
            {
                "id": len(db.tasks) + 1,
                "grievance_id": gid,
                "category": "pothole",
                "urgency": "high",
                "summary": f"Pothole returned after repair #{idx}",
                "status": "open",
                "cluster_id": None,
                "priority_score": 0.0,
                "priority_breakdown": {},
                "sla_due_at": None,
                "escalation_level": 0,
                "created_at": r_time + timedelta(days=5),
            }
        )

    # Clean road: Road-Clean (ward 2) with 1 repair and 1 complaint
    clean_time = now - timedelta(days=30)
    db.repairs.append(
        {
            "id": 99,
            "asset_ref": "Road-Clean",
            "category": "pothole",
            "location": (26.9200, 80.9900),
            "repaired_at": clean_time,
        }
    )
    gid_clean = len(db.grievances) + 1
    db.grievances.append({"id": gid_clean, "ward_id": 2, "location": (26.9201, 80.9901)})
    db.tasks.append(
        {
            "id": len(db.tasks) + 1,
            "grievance_id": gid_clean,
            "category": "pothole",
            "urgency": "normal",
            "summary": "Single pothole",
            "status": "open",
            "cluster_id": None,
            "priority_score": 0.0,
            "priority_breakdown": {},
            "sla_due_at": None,
            "escalation_level": 0,
            "created_at": clean_time + timedelta(days=5),
        }
    )

    client = TestClient(app)
    run_resp = client.post("/rootcause/run")
    assert run_resp.status_code == 200
    data = run_resp.json()
    assert data["alerts_upserted"] == 1

    alert = data["alerts"][0]
    assert alert["asset_ref"] == "Road-NH24"
    assert alert["score"] > 0
    assert alert["ai_label"] == "AI-generated suggestion: officer to confirm"
    assert alert["status"] == "pending"

    # Nearby open tasks on Road-NH24 got +3 recurrence_bonus
    assert db.tasks[0]["priority_breakdown"]["recurrence_bonus"] == 3.0

    # Clean road was ignored
    alerts = client.get("/rootcause/alerts").json()
    assert len(alerts) == 1
    assert all(a["asset_ref"] != "Road-Clean" for a in alerts)

    # Officer accepts, then another decision rejects (or test both decisions)
    acc = client.post(
        f"/rootcause/alerts/{alert['id']}/decision",
        json={"decision": "accept", "officer": "eng_1", "note": "Schedule core test"},
    )
    assert acc.status_code == 200
    assert acc.json()["status"] == "accepted"

    rej = client.post(
        f"/rootcause/alerts/{alert['id']}/decision",
        json={"decision": "reject", "officer": "eng_2", "note": "Duplicate utility cut"},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"
    # Rejection removes recurrence bonus
    assert db.tasks[0]["priority_breakdown"]["recurrence_bonus"] == 0.0

    actions = [a["action"] for a in db.audit_log]
    assert "rootcause_detected" in actions
    assert "rootcause_accepted" in actions
    assert "rootcause_rejected" in actions
