"""Tests for Phase 1: PII masking, extraction, deterministic routing, and review queue."""

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.llm import register_mock
from app.intake import masking
from app.intake.schemas import Category, Extraction, Issue, Urgency
from app.main import app


class _FakeCursor:
    """Minimal dict_row-like cursor backed by an in-memory store for Phase 1 tests."""

    def __init__(self, db: "_FakeDB") -> None:
        self._db = db
        self._one: dict[str, Any] | None = None
        self._many: list[dict[str, Any]] = []

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split())
        self._one = None
        self._many = []

        if q.startswith("SELECT department_code FROM category_map"):
            dept = self._db.category_map.get(params[0])
            self._one = {"department_code": dept} if dept else None
        elif q.startswith("SELECT id FROM wards"):
            self._one = None
        elif q.startswith("SELECT nextval('grievance_public_seq')"):
            self._db.seq += 1
            self._one = {"seq": self._db.seq}
        elif q.startswith("INSERT INTO grievances"):
            gid = len(self._db.grievances) + 1
            if "ST_SetSRID" in q:
                (
                    public_id,
                    raw_text,
                    masked_text,
                    _lng,
                    _lat,
                    location_text,
                    ward_id,
                    channel,
                    language,
                    pii_findings,
                    overall_confidence,
                    needs_review,
                    review_reason,
                ) = params
            else:
                (
                    public_id,
                    raw_text,
                    masked_text,
                    location_text,
                    ward_id,
                    channel,
                    language,
                    pii_findings,
                    overall_confidence,
                    needs_review,
                    review_reason,
                ) = params
            row = {
                "id": gid,
                "public_id": public_id,
                "raw_text": raw_text,
                "masked_text": masked_text,
                "location_text": location_text,
                "ward_id": ward_id,
                "channel": channel,
                "language": language,
                "pii_findings": pii_findings.obj,
                "overall_confidence": overall_confidence,
                "status": "open",
                "needs_review": needs_review,
                "review_reason": review_reason,
                "created_at": "2026-12-05T00:00:00Z",
            }
            self._db.grievances.append(row)
            self._one = {"id": gid}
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
                needs_review,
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
                "needs_review": needs_review,
                "status": "open",
                "cluster_id": None,
                "priority_score": 0.0,
                "priority_breakdown": {},
                "sla_due_at": None,
                "escalation_level": 0,
                "created_at": datetime.now(timezone.utc),
            }
            self._db.tasks.append(row)
            self._one = {
                "id": tid,
                "suffix": suffix,
                "category": category,
                "department_code": department_code,
                "urgency": urgency,
            }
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
        elif "FROM grievances WHERE public_id = %s" in q:
            match = next(
                (g for g in self._db.grievances if g["public_id"] == params[0]), None
            )
            self._one = dict(match) if match else None
        elif q.startswith("SELECT COUNT(*) AS pending FROM tasks"):
            gid = params[0]
            pending = sum(
                1
                for t in self._db.tasks
                if t["grievance_id"] == gid
                and (t["department_code"] is None or t["needs_review"])
            )
            self._one = {"pending": pending}
        elif "FROM tasks WHERE grievance_id = %s" in q:
            self._many = [
                {
                    "id": t["id"],
                    "suffix": t["suffix"],
                    "category": t["category"],
                    "sub_type": t["sub_type"],
                    "summary": t["summary"],
                    "department": t["department_code"],
                    "urgency": t["urgency"],
                    "confidence": t["confidence"],
                    "needs_review": t["needs_review"],
                    "status": t["status"],
                    "created_at": t["created_at"],
                }
                for t in self._db.tasks
                if t["grievance_id"] == params[0]
            ]
        elif "WHERE g.needs_review = TRUE" in q or "WHERE needs_review = TRUE" in q:
            self._many = [
                dict(g) for g in reversed(self._db.grievances) if g["needs_review"]
            ]
        elif q.startswith("SELECT code FROM departments"):
            code = params[0]
            self._one = {"code": code} if code in self._db.departments else None
        elif q.startswith("SELECT id, grievance_id, urgency"):
            self._one = next((dict(t) for t in self._db.tasks if t['id'] == params[0]), None)
        elif q.startswith("UPDATE tasks SET department_code") and 'duplicate_of_task_id' not in q:
            dept, tid = params
            task = next((t for t in self._db.tasks if t["id"] == tid), None)
            if task:
                task["department_code"] = dept
                task["needs_review"] = False
                self._one = dict(task)
        elif q.startswith("UPDATE grievances SET needs_review = FALSE"):
            gid = params[0]
            g = next((x for x in self._db.grievances if x["id"] == gid), None)
            if g:
                g["needs_review"] = False
                g["review_reason"] = None
        elif q.startswith("SELECT t.id, t.urgency, t.category, t.cluster_id"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                g = next((x for x in self._db.grievances if x["id"] == t["grievance_id"]), {})
                self._one = {**t, "ward_id": g.get("ward_id")}
        elif q.startswith("SELECT 1 FROM root_cause_alerts"):
            self._one = None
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
        elif q.startswith("SELECT t.id, t.category, t.summary, t.department_code"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                self._one = {
                    **t,
                    "has_embedding": False,
                    "embedding_text": None,
                    "ward_id": None,
                    "location": None,
                }
        elif q.startswith("UPDATE tasks SET embedding"):
            pass

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _FakeConn:
    def __init__(self, db: "_FakeDB") -> None:
        self._db = db

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._db)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _FakeDB:
    def __init__(self) -> None:
        self.seq = 999
        self.departments = {"PWD", "MC", "ELEC", "WATER"}
        self.category_map = {
            "pothole": "PWD",
            "road_damage": "PWD",
            "drain_blockage": "MC",
            "garbage": "MC",
            "sewage": "MC",
            "streetlight": "ELEC",
            "power_fault": "ELEC",
            "water_supply": "WATER",
            "water_leak": "WATER",
        }
        self.grievances: list[dict[str, Any]] = []
        self.tasks: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []

    @contextmanager
    def connect(self):
        yield _FakeConn(self)


def test_mask_pii_hindi_english_hinglish_and_fallback(monkeypatch) -> None:
    """PII masking redacts phone, Aadhaar, PIN, email, and names even without Presidio."""
    monkeypatch.setattr(masking, "_PRESIDIO_LOADED", False)

    hindi = "मेरा नाम रमेश कुमार है, फोन 9876543210, आधार 1234 5678 9012, पिन 226001"
    masked_hi, findings_hi = masking.mask_pii(hindi)
    assert "9876543210" not in masked_hi
    assert "1234 5678 9012" not in masked_hi
    assert "226001" not in masked_hi
    assert "रमेश कुमार" not in masked_hi
    assert "<PHONE>" in masked_hi
    assert "<AADHAAR>" in masked_hi
    assert "<PIN>" in masked_hi
    assert {f["type"] for f in findings_hi} >= {"PHONE", "AADHAAR", "PIN", "PERSON"}

    hinglish = "Mera naam Amit Verma bol raha hu, email amit@example.com, +91 9123456789"
    masked_hg, _ = masking.mask_pii(hinglish)
    assert "Amit Verma" not in masked_hg
    assert "amit@example.com" not in masked_hg
    assert "9123456789" not in masked_hg


def test_hindi_three_issue_split_and_pii_never_sent_to_llm(monkeypatch) -> None:
    """Hindi complaint with 3 issues creates 1 parent + 3 tasks (PWD, MC, ELEC) and masks PII."""
    db = _FakeDB()
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "review_threshold", 0.6)

    captured_prompts: list[str] = []

    def _mock_extract(prompt_val: Any) -> Extraction:
        text = prompt_val.to_string() if hasattr(prompt_val, "to_string") else str(prompt_val)
        captured_prompts.append(text)
        return Extraction(
            issues=[
                Issue(
                    category=Category.pothole,
                    sub_type="deep_pothole",
                    urgency=Urgency.high,
                    summary="Large pothole on main road",
                    confidence=0.92,
                ),
                Issue(
                    category=Category.drain_blockage,
                    sub_type="overflowing_drain",
                    urgency=Urgency.normal,
                    summary="Blocked drain overflowing",
                    confidence=0.88,
                ),
                Issue(
                    category=Category.streetlight,
                    sub_type="lamp_outage",
                    urgency=Urgency.high,
                    summary="Streetlight not working",
                    confidence=0.90,
                ),
            ],
            location_text="Alambagh Chauraha, Lucknow",
            language="hi",
            overall_confidence=0.90,
        )

    register_mock(Extraction, _mock_extract)
    client = TestClient(app)

    raw_text = (
        "मेरा नाम सुरेश शर्मा है, फोन 9876543210, आधार 1234-5678-9012। "
        "आलमबाग चौराहा पर बड़ा गड्ढा है, नाली जाम है और स्ट्रीट लाइट खराब है।"
    )
    resp = client.post("/grievance", json={"text": raw_text, "lat": 26.82, "lng": 80.91})
    assert resp.status_code == 200
    data = resp.json()

    assert data["public_id"] == "JS-1000"
    assert data["needs_review"] is False
    assert data["original_text"] == raw_text
    assert "9876543210" not in data["masked_text"]
    assert "1234-5678-9012" not in data["masked_text"]
    assert len(captured_prompts) == 1
    assert "9876543210" not in captured_prompts[0]
    assert "1234-5678-9012" not in captured_prompts[0]

    tasks = data["tasks"]
    assert [(t["suffix"], t["department"]) for t in tasks] == [
        ("A", "PWD"),
        ("B", "MC"),
        ("C", "ELEC"),
    ]

    get_resp = client.get("/grievance/JS-1000")
    assert get_resp.status_code == 200
    assert len(get_resp.json()["tasks"]) == 3

    actions = [entry["action"] for entry in db.audit_log]
    assert "pii_masked" in actions
    assert "extracted" in actions
    assert "routed" in actions


def test_low_confidence_goes_to_review_queue_and_reroute(monkeypatch) -> None:
    """Low-confidence extraction lands in /review-queue and can be rerouted."""
    db = _FakeDB()
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "review_threshold", 0.6)

    register_mock(
        Extraction,
        lambda _p: Extraction(
            issues=[
                Issue(
                    category=Category.other,
                    sub_type="unclear_issue",
                    urgency=Urgency.normal,
                    summary="Unclear civic issue",
                    confidence=0.40,
                )
            ],
            location_text="Gomti Nagar",
            language="en",
            overall_confidence=0.40,
        ),
    )

    client = TestClient(app)
    resp = client.post("/grievance", json={"text": "Something is broken near Gomti Nagar", "lat": 26.85, "lng": 81.0})
    assert resp.status_code == 200
    data = resp.json()
    assert data["needs_review"] is True
    task_id = data["tasks"][0]["id"]
    assert data["tasks"][0]["department"] is None

    queue = client.get("/review-queue").json()
    assert len(queue) == 1
    assert queue[0]["public_id"] == data["public_id"]

    reroute_resp = client.post(
        f"/tasks/{task_id}/reroute",
        json={"department_code": "PWD", "officer": "officer_1"},
    )
    assert reroute_resp.status_code == 200
    assert reroute_resp.json()["department_code"] == "PWD"
    assert reroute_resp.json()["needs_review"] is False

    assert client.get("/review-queue").json() == []
    assert any(a["action"] == "rerouted" and a["actor"] == "officer_1" for a in db.audit_log)


def test_embeddings_finish_before_shared_workflow_lock(monkeypatch):
    """Provider latency must not hold the lock used by votes and timeout closure."""
    from app.routing import service
    db = _FakeDB()
    events = []
    extraction = Extraction(issues=[Issue(category='water_supply', sub_type='outage', urgency='normal', summary='Water supply outage', confidence=.99)], language='en', overall_confidence=.99)
    monkeypatch.setattr(service, 'extract', lambda *args, **kwargs: extraction)
    original_embed = service.embed_text
    original_lock = service.lock_workflow
    original_cluster = service.assign_cluster
    def embed(text):
        assert 'lock' not in events
        events.append('embedding')
        return original_embed(text)
    def lock(conn):
        events.append('lock')
        return original_lock(conn)
    def cluster(conn, task_id, prepared_embedding=None):
        assert 'lock' in events and prepared_embedding is not None
        events.append('cluster')
        return original_cluster(conn, task_id, prepared_embedding=prepared_embedding)
    monkeypatch.setattr(service, 'embed_text', embed)
    monkeypatch.setattr(service, 'lock_workflow', lock)
    monkeypatch.setattr(service, 'assign_cluster', cluster)
    with db.connect() as conn:
        result = service.create_grievance(conn, 'Water supply outage', lat=26.45, lng=80.33)
    assert result['tasks'] and events == ['embedding', 'lock', 'cluster']
