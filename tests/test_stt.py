"""Tests for Phase 6: speech-to-text intake, low-confidence confirmation, and validation."""

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.llm import register_mock
from app.intake.schemas import Category, Extraction, FollowUp, Issue, Urgency
from app.intake.stt import register_mock_stt
from app.main import app
from tests.test_intake_sessions import _FakeSessionDB


def _setup_mocks(monkeypatch, db: _FakeSessionDB) -> None:
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "stt_provider", "mock")
    monkeypatch.setattr(settings, "stt_review_threshold", 0.5)

    register_mock(
        FollowUp,
        lambda p: FollowUp(
            complete=True, missing_fields=[], next_question=None, language="hi"
        )
        if "काकादेव" in str(p)
        else FollowUp(
            complete=False,
            missing_fields=["urgency_detail"],
            next_question="यह समस्या कब से है?",
            language="hi",
        ),
    )
    register_mock(
        Extraction,
        lambda _p: Extraction(
            issues=[
                Issue(
                    category=Category.pothole,
                    sub_type="deep_pothole",
                    urgency=Urgency.high,
                    summary="Deep pothole on road",
                    confidence=0.91,
                )
            ],
            location_text="Kakadeo",
            language="hi",
            overall_confidence=0.91,
        ),
    )


def test_clean_audio_routes_normally_for_session_and_oneshot(monkeypatch) -> None:
    """Clean audio transcripts start/reply a voice session and create a one-shot grievance."""
    db = _FakeSessionDB()
    _setup_mocks(monkeypatch, db)

    register_mock_stt(
        lambda _b, fn, _hint: {
            "text": "काकादेव मेन रोड के पास, कल से" if "reply" in fn else "सड़क पर बड़ा गड्ढा है",
            "language": "hi",
            "confidence": 0.92,
        }
    )

    client = TestClient(app)

    # 1) A supplied pin is already confirmed; ask the genuinely missing duration.
    r_start = client.post(
        "/intake/start-audio",
        files={"audio": ("start.webm", b"fake-webm-bytes", "audio/webm")},
        data={"language_hint": "hi", "lat": "26.452", "lng": "80.292"},
    )
    assert r_start.status_code == 200
    sdata = r_start.json()
    assert sdata["needs_confirmation"] is False
    assert sdata["done"] is False
    assert sdata["missing_fields"] == ["urgency_detail"]
    assert sdata["transcript"] == "सड़क पर बड़ा गड्ढा है"
    sid = sdata["session_id"]

    # 2) /intake/{sid}/reply-audio -> completes and creates JS-1000
    r_reply = client.post(
        f"/intake/{sid}/reply-audio",
        files={"audio": ("reply.wav", b"fake-wav-bytes", "audio/wav")},
    )
    assert r_reply.status_code == 200
    rdata = r_reply.json()
    assert rdata["needs_confirmation"] is False
    assert rdata["done"] is True
    assert rdata["public_id"] == "JS-1000"
    assert rdata["transcript"] == "काकादेव मेन रोड के पास, कल से"

    # 3) /grievance/audio -> one-shot grievance
    r_one = client.post(
        "/grievance/audio",
        files={"audio": ("oneshot.mp3", b"fake-mp3-bytes", "audio/mpeg")},
        data={"location_text": "Kakadeo", "lat": "26.452", "lng": "80.292"},
    )
    assert r_one.status_code == 200
    assert r_one.json()["public_id"] == "JS-1001"
    assert r_one.json()["needs_review"] is False

    register_mock_stt(None)


def test_low_confidence_stt_requires_confirmation_or_flags_review(monkeypatch) -> None:
    """Low-confidence STT returns needs_confirmation=True on chat and needs_review=True on one-shot."""
    db = _FakeSessionDB()
    _setup_mocks(monkeypatch, db)

    register_mock_stt(
        lambda _b, _fn, _hint: {
            "text": "mmm...",
            "language": "hi",
            "confidence": 0.25,
        }
    )

    client = TestClient(app)

    r_start = client.post(
        "/intake/start-audio",
        files={"audio": ("garbled.m4a", b"garbled-audio", "audio/mp4")},
    )
    assert r_start.status_code == 200
    assert r_start.json()["needs_confirmation"] is True
    assert r_start.json()["transcript"] == "mmm..."
    assert len(db.sessions) == 0  # did not silently proceed

    r_one = client.post(
        "/grievance/audio",
        files={"audio": ("garbled.opus", b"garbled-audio", "audio/opus")},
        data={"lat": "26.452", "lng": "80.292"},
    )
    assert r_one.status_code == 200
    assert r_one.json()["needs_review"] is True
    assert "low-confidence transcript" in db.grievances[0]["review_reason"]

    register_mock_stt(None)


def test_unsupported_or_oversized_audio_rejected(monkeypatch) -> None:
    """Unsupported file type or oversized audio (>10 MB) returns 400."""
    db = _FakeSessionDB()
    _setup_mocks(monkeypatch, db)
    monkeypatch.setattr(settings, "stt_max_bytes", 1024)

    client = TestClient(app)

    r_bad_ext = client.post(
        "/intake/start-audio",
        files={"audio": ("notes.txt", b"hello", "text/plain")},
    )
    assert r_bad_ext.status_code == 400

    r_big = client.post(
        "/grievance/audio",
        files={"audio": ("huge.webm", b"x" * 2048, "audio/webm")},
        data={"lat": "26.452", "lng": "80.292"},
    )
    assert r_big.status_code == 400
