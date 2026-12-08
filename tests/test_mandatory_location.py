"""Registration requires a tagged or citizen-confirmed detected location on every path."""
import pytest
from fastapi.testclient import TestClient
from app.core.errors import LocationRequired
from app.core.config import settings
from app.core.llm import register_mock
from app.intake.schemas import FollowUp
from app.intake.sessions import finalize
from app.main import app
from app.routing.service import create_grievance
from tests.test_intake_sessions import _FakeSessionDB, _register_default_extraction_mock


def test_direct_text_registration_requires_pin_before_database_or_ai(monkeypatch):
    monkeypatch.setattr('app.intake.router.get_conn',lambda:pytest.fail('Missing location must not reach the database'))
    response=TestClient(app).post('/grievance',json={'text':'Pothole at Hazratganj, Lucknow','location_text':'Hazratganj, Lucknow'},headers={'Origin':settings.cors_origin_list[0]})
    assert response.status_code==422
    assert response.json()['code']=='location_required'
    assert response.headers['access-control-allow-origin']==settings.cors_origin_list[0]


def test_direct_audio_registration_requires_location_before_transcription(monkeypatch):
    monkeypatch.setattr('app.intake.router.transcribe',lambda *args,**kwargs:pytest.fail('Location required before one-shot audio registration'))
    response=TestClient(app).post('/grievance/audio',files={'audio':('complaint.webm',b'audio','audio/webm')})
    assert response.status_code==422
    assert response.json()['code']=='location_required'


def test_llm_cannot_waive_location_requirement(monkeypatch):
    db=_FakeSessionDB()
    monkeypatch.setattr('app.intake.router.get_conn',db.connect)
    monkeypatch.setattr(settings,'llm_provider','mock')
    register_mock(FollowUp,lambda _:FollowUp(complete=True,language='en'))
    response=TestClient(app).post('/intake/start',json={'text':'A pothole at Hazratganj, Lucknow, since yesterday.'})
    assert response.status_code==200
    assert response.json()['done'] is False
    assert response.json()['location_required'] is True
    assert response.json()['missing_fields']==['location']
    assert not db.grievances


def test_core_creation_and_finalize_have_independent_guards():
    with pytest.raises(LocationRequired):
        create_grievance(None,raw_text='An issue in Kanpur',location_text='Kanpur')
    with pytest.raises(LocationRequired):
        finalize(None,{'lat':None,'lng':None},incomplete_reason='question limit reached')


def test_other_missing_details_can_still_go_to_review_after_location_is_added(monkeypatch):
    db=_FakeSessionDB()
    monkeypatch.setattr('app.intake.router.get_conn',db.connect)
    monkeypatch.setattr(settings,'llm_provider','mock')
    monkeypatch.setattr(settings,'max_followup_turns',1)
    register_mock(FollowUp,lambda _:FollowUp(complete=False,missing_fields=['urgency_detail'],next_question='Since when?',language='en'))
    _register_default_extraction_mock()
    client=TestClient(app)
    first=client.post('/intake/start',json={'text':'Pothole','lat':26.85,'lng':80.94})
    assert first.json()['done'] is False
    response=client.post('/intake/'+first.json()['session_id']+'/reply',json={'text':'skip'})
    assert response.status_code==200
    assert response.json()['done'] is True
    assert response.json()['needs_review'] is True
