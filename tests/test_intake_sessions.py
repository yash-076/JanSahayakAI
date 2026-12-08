"""Tests for Phase 1b: conversational intake loop, skip handling, PII masking, and turn limits."""

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.llm import register_mock
from app.intake.schemas import Category, Extraction, FollowUp, Issue, Urgency
from app.main import app


class _FakeSessionCursor:
    """In-memory cursor supporting both intake_sessions and Phase 1 grievance tables."""

    def __init__(self, db: "_FakeSessionDB") -> None:
        self._db = db
        self._one: dict[str, Any] | None = None
        self._many: list[dict[str, Any]] = []

    def __enter__(self) -> "_FakeSessionCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split())
        self._one = None
        self._many = []

        if q.startswith("INSERT INTO intake_sessions"):
            sid, turns, acc_masked, acc_raw, lat, lng, language, input_mode = params
            row = {
                "id": sid,
                "status": "active",
                "turn_count": 0,
                "turns": list(turns.obj),
                "accumulated_masked": acc_masked,
                "accumulated_raw": acc_raw,
                "lat": lat,
                "lng": lng,
                "language": language,
                "input_mode": input_mode,
                "public_id": None,
                "created_at": "2026-12-05T00:00:00Z",
                "updated_at": "2026-12-05T00:00:00Z",
            }
            self._db.sessions[sid] = row
            self._one = dict(row)
        elif q.startswith("SELECT * FROM intake_sessions WHERE id = %s"):
            row = self._db.sessions.get(params[0])
            self._one = dict(row) if row else None
        elif q.startswith("UPDATE intake_sessions SET lat = %s"):
            lat, lng, resolution, sid = params
            self._db.sessions[sid].update(lat=lat, lng=lng, location_resolution=resolution.obj)
        elif q.startswith("UPDATE grievances SET location_resolution = %s"):
            resolution, gid = params
            next(row for row in self._db.grievances if row["id"] == gid)["location_resolution"] = resolution.obj
        elif q.startswith("UPDATE intake_sessions SET location_resolution = %s"):
            resolution, sid = params
            self._db.sessions[sid]["location_resolution"] = resolution.obj
        elif q.startswith("SELECT id AS session_id"):
            row = self._db.sessions.get(params[0])
            if row:
                self._one = {
                    "session_id": row["id"],
                    "status": row["status"],
                    "turn_count": row["turn_count"],
                    "turns": row["turns"],
                    "language": row["language"],
                    "input_mode": row["input_mode"],
                    "public_id": row["public_id"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
        elif q.startswith("UPDATE intake_sessions SET status = 'closed'"):
            public_id, sid = params
            row = self._db.sessions[sid]
            row["status"] = "closed"
            row["public_id"] = public_id
        elif q.startswith("UPDATE intake_sessions SET turn_count = %s, turns = %s, updated_at"):
            turn_count, turns, sid = params
            row = self._db.sessions[sid]
            row["turn_count"] = turn_count
            row["turns"] = list(turns.obj)
        elif q.startswith("UPDATE intake_sessions SET turn_count = %s, turns = %s, accumulated_masked"):
            turn_count, turns, acc_masked, acc_raw, language, sid = params
            row = self._db.sessions[sid]
            row["turn_count"] = turn_count
            row["turns"] = list(turns.obj)
            row["accumulated_masked"] = acc_masked
            row["accumulated_raw"] = acc_raw
            row["language"] = language
        elif q.startswith("UPDATE intake_sessions SET turns = %s"):
            turns, acc_masked, acc_raw, language, sid = params
            row = self._db.sessions[sid]
            row["turns"] = list(turns.obj)
            row["accumulated_masked"] = acc_masked
            row["accumulated_raw"] = acc_raw
            row["language"] = language
        elif q.startswith("SELECT department_code FROM category_map"):
            dept = self._db.category_map.get(params[0])
            self._one = {"department_code": dept} if dept else None
        elif q.startswith("SELECT id FROM wards"):
            self._one = None
        elif q.startswith("SELECT nextval('grievance_public_seq')"):
            self._db.seq += 1
            self._one = {"seq": self._db.seq}
        elif q.startswith("INSERT INTO grievances"):
            gid = len(self._db.grievances) + 1
            public_id = params[0]
            needs_review = params[-2]
            review_reason = params[-1]
            self._db.grievances.append(
                {
                    "id": gid,
                    "public_id": public_id,
                    "needs_review": needs_review,
                    "review_reason": review_reason,
                }
            )
            self._one = {"id": gid}
        elif q.startswith("INSERT INTO tasks"):
            tid = len(self._db.tasks) + 1
            (
                grievance_id,
                suffix,
                _title,
                _desc,
                category,
                _sub_type,
                _summary,
                department_code,
                urgency,
                _confidence,
                _needs_review,
            ) = params
            row = {
                "id": tid,
                "grievance_id": grievance_id,
                "suffix": suffix,
                "category": category,
                "summary": _summary,
                "department_code": department_code,
                "urgency": urgency,
                "status": "open",
                "cluster_id": None,
                "priority_score": 0.0,
                "priority_breakdown": {},
                "sla_due_at": None,
                "escalation_level": 0,
                "created_at": datetime.now(timezone.utc),
            }
            self._db.tasks.append(row)
            self._one = dict(row)
        elif q.startswith("SELECT t.id, t.urgency, t.category, t.cluster_id"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                self._one = {**t, "ward_id": None}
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

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _FakeSessionConn:
    def __init__(self, db: "_FakeSessionDB") -> None:
        self._db = db

    def cursor(self) -> _FakeSessionCursor:
        return _FakeSessionCursor(self._db)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _FakeSessionDB:
    def __init__(self) -> None:
        self.seq = 999
        self.category_map = {"pothole": "PWD", "water_leak": "WATER"}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.grievances: list[dict[str, Any]] = []
        self.tasks: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []

    @contextmanager
    def connect(self):
        yield _FakeSessionConn(self)


def _register_default_extraction_mock(captured: list[str] | None = None) -> None:
    def _mock_ext(prompt_val: Any) -> Extraction:
        if captured is not None:
            text = (
                prompt_val.to_string()
                if hasattr(prompt_val, "to_string")
                else str(prompt_val)
            )
            captured.append(text)
        return Extraction(
            issues=[
                Issue(
                    category=Category.pothole,
                    sub_type="road_pothole",
                    urgency=Urgency.high,
                    summary="Deep pothole on road",
                    confidence=0.9,
                )
            ],
            location_text="Hazratganj",
            language="hi",
            overall_confidence=0.9,
        )

    register_mock(Extraction, _mock_ext)


def test_confirmed_written_address_finishes_without_pin_or_repeated_location_question(monkeypatch):
    db = _FakeSessionDB()
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")
    # Even if the LLM repeats its location request, explicit confirmation wins.
    register_mock(FollowUp, lambda _: FollowUp(
        complete=False, missing_fields=["location"], next_question="Where?", language="en"))
    _register_default_extraction_mock()
    client = TestClient(app)
    first = client.post('/intake/start', json={
        'text': 'B block govind nagar, kanpur me 2 din se paani ki samasya hai',
    }).json()
    assert first['done'] is False
    assert not db.grievances
    resolution = {'source': 'confirmed_text', 'precision': 'unknown',
                  'label': 'B block govind nagar, kanpur',
                  'source_phrases': ['B block govind nagar', 'kanpur']}
    response = client.post(f"/intake/{first['session_id']}/reply", json={
        'text': 'I confirm this written address.', 'location_resolution': resolution,
    })
    assert response.status_code == 200
    assert response.json()['done'] is True
    session = db.sessions[first['session_id']]
    assert session['lat'] is None and session['lng'] is None
    assert db.grievances[0]['location_resolution']['precision'] == 'unknown'


def test_complete_complaint_finishes_immediately(monkeypatch) -> None:
    """(a) A complaint with category, location, and urgency completes at once."""
    db = _FakeSessionDB()
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")

    register_mock(
        FollowUp,
        lambda _p: FollowUp(
            complete=True, missing_fields=[], next_question=None, language="hi"
        ),
    )
    _register_default_extraction_mock()

    client = TestClient(app)
    resp = client.post(
        "/intake/start",
        json={"text": "हजरतगंज में 3 दिन से बड़ा गड्ढा है, गाड़ियां गिर रही हैं", "lat": 26.85, "lng": 80.94},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["done"] is True
    assert data["public_id"] == "JS-1000"
    assert data["tasks"][0]["department"] == "PWD"


def test_missing_location_asks_once_then_completes_and_masks_pii(monkeypatch) -> None:
    """(b, d, e) Missing location asks 1 question, reply with PII masks PII before LLM, and audits every turn."""
    db = _FakeSessionDB()
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")

    followup_prompts: list[str] = []
    extract_prompts: list[str] = []

    def _mock_followup(prompt_val: Any) -> FollowUp:
        txt = prompt_val.to_string() if hasattr(prompt_val, "to_string") else str(prompt_val)
        followup_prompts.append(txt)
        if "Hazratganj" in txt or "हजरतगंज" in txt:
            return FollowUp(
                complete=True, missing_fields=[], next_question=None, language="hi"
            )
        return FollowUp(
            complete=False,
            missing_fields=["location"],
            next_question="यह समस्या किस जगह या इलाके में है?",
            language="hi",
        )

    register_mock(FollowUp, _mock_followup)
    _register_default_extraction_mock(extract_prompts)

    client = TestClient(app)
    start_resp = client.post(
        "/intake/start",
        json={"text": "सड़क पर बड़ा गड्ढा है, कल से परेशानी हो रही है"},
    )
    assert start_resp.status_code == 200
    sdata = start_resp.json()
    assert sdata["done"] is False
    assert sdata["missing_fields"] == ["location"]
    sid = sdata["session_id"]

    # Reply includes phone + Aadhaar — neither may ever reach FollowUp or Extraction LLM.
    reply_resp = client.post(
        f"/intake/{sid}/reply",
        json={"text": "हजरतगंज चौराहा के पास, मेरा फोन 9876543210 और आधार 1234 5678 9012", "lat": 26.85, "lng": 80.94},
    )
    assert reply_resp.status_code == 200
    rdata = reply_resp.json()
    assert rdata["done"] is True
    assert rdata["public_id"] == "JS-1000"
    assert len(db.grievances) == 1

    # (d) PII never reached any LLM prompt.
    for prompt_txt in followup_prompts + extract_prompts:
        assert "9876543210" not in prompt_txt
        assert "1234 5678 9012" not in prompt_txt

    # GET /intake/{session_id} returns masked turns only.
    get_resp = client.get(f"/intake/{sid}")
    assert get_resp.status_code == 200
    turns_text = " ".join(t["text"] for t in get_resp.json()["turns"])
    assert "9876543210" not in turns_text
    assert "1234 5678 9012" not in turns_text

    # (e) Every turn is in audit_log.
    actions = [a["action"] for a in db.audit_log]
    assert "intake_message" in actions
    assert "followup_question" in actions
    assert "followup_reply" in actions


def test_pata_nahi_cannot_skip_mandatory_location(monkeypatch) -> None:
    """No location means no grievance, even when the maximum turn count is reached."""
    db = _FakeSessionDB()
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "max_followup_turns", 3)

    register_mock(
        FollowUp,
        lambda _p: FollowUp(
            complete=False,
            missing_fields=["location"],
            next_question="कृपया जगह बताएं?",
            language="hi",
        ),
    )
    _register_default_extraction_mock()

    client = TestClient(app)
    r0 = client.post("/intake/start", json={"text": "सड़क खराब है"})
    assert r0.status_code == 200
    assert r0.json()["done"] is False
    sid = r0.json()["session_id"]

    # The general question limit never waives a mandatory location.
    r1 = client.post(f"/intake/{sid}/reply", json={"text": "pata nahi"})
    assert r1.json()["done"] is False
    r2 = client.post(f"/intake/{sid}/reply", json={"text": "pata nahi"})
    assert r2.json()["done"] is False
    r3 = client.post(f"/intake/{sid}/reply", json={"text": "pata nahi"})
    assert r3.status_code == 200
    final_data = r3.json()
    assert final_data["done"] is False
    assert final_data["location_required"] is True
    assert final_data["missing_fields"] == ["location"]
    assert db.grievances == []
