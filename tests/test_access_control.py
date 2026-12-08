"""Exercise the real API guard; no trusted-staff dependency override here."""
from contextlib import contextmanager
from unittest.mock import MagicMock
import os
import uuid

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.access import service, tracking, router
from app.channels.service import initial_state
from app.core.config import settings

ACTOR = {'role':'citizen','bot_id':'test-bot','peer':'1001'}


@pytest.fixture
def client():
    assert service.authorize_request not in app.dependency_overrides
    return TestClient(app)


@pytest.mark.parametrize('path', ['/citizen/complaints','/grievance/JS-1000','/grievance/JS-1000/timeline','/tasks','/tasks/1','/tasks/1/resolution','/audit','/admin/operations','/intake/another-draft'])
def test_no_identity_headers_or_reference_can_replace_signin(client, path):
    response=client.get(path,headers={'X-Telegram-User-Id':'1001'})
    assert response.status_code==401
    assert response.headers['cache-control']=='no-store'


@pytest.mark.parametrize('path', ['/tasks','/grievance/JS-1000','/grievance/JS-1000/timeline','/tasks/1/resolution','/tasks/1/verification','/clusters','/audit','/admin/operations'])
def test_citizen_cannot_use_staff_data_apis(client,monkeypatch,path):
    monkeypatch.setattr(service,'authenticate',lambda req:dict(ACTOR))
    assert client.get(path).status_code==403


def test_owned_list_uses_session_identity_not_query(client,monkeypatch):
    monkeypatch.setattr(service,'authenticate',lambda req:dict(ACTOR))
    @contextmanager
    def tx(): yield None
    monkeypatch.setattr(router,'get_conn',tx)
    seen=[]
    monkeypatch.setattr(router,'list_owned',lambda conn,actor,page:seen.append(actor) or [{'public_id':'JS-OWN'}])
    result=client.get('/citizen/complaints?peer=9999&bot_id=other')
    assert result.json()==[{'public_id':'JS-OWN'}] and seen==[ACTOR]


@pytest.mark.parametrize('path,method', [('/citizen/complaints/JS-OTHER','get'),('/intake/other-draft','get'),('/intake/other-draft/reply','post'),('/tasks/99/citizen-confirm','post'),('/tasks/99/evidence','post')])
def test_foreign_ids_are_rejected_before_handlers(client,monkeypatch,path,method):
    monkeypatch.setattr(service,'authenticate',lambda req:dict(ACTOR))
    @contextmanager
    def tx(): yield None
    monkeypatch.setattr(service,'get_conn',tx)
    monkeypatch.setattr(router,'get_conn',tx)
    def deny(*args,**kwargs): raise HTTPException(404,'Complaint or draft not found in your account.')
    monkeypatch.setattr(service,'check_owner',deny)
    monkeypatch.setattr(tracking,'check_owner',deny)
    response=getattr(client,method)(path,json={'text':'attempt','resolved':True}) if method=='post' else client.get(path)
    assert response.status_code==404


def test_owner_cannot_upload_staff_after_evidence(client,monkeypatch):
    monkeypatch.setattr(service,'authenticate',lambda req:dict(ACTOR))
    @contextmanager
    def tx(): yield None
    monkeypatch.setattr(service,'get_conn',tx)
    monkeypatch.setattr(service,'check_owner',lambda *args,**kw:None)
    response=client.post('/tasks/1/evidence',data={'kind':'after'},files={'file':('after.jpg',b'bytes','image/jpeg')})
    assert response.status_code==403


def test_request_identity_reaches_synchronous_intake_and_is_reset(client,monkeypatch):
    from app.intake import router as intake
    monkeypatch.setattr(service,'authenticate',lambda req:dict(ACTOR))
    @contextmanager
    def tx(): yield None
    monkeypatch.setattr(intake,'get_conn',tx)
    seen=[]
    monkeypatch.setattr(intake,'start_session',lambda *args,**kw:seen.append(service.identity.get()) or {'done':False,'session_id':str(uuid.uuid4())})
    response=client.post('/intake/start',json={'text':'Synthetic issue','lat':26.5,'lng':80.3})
    assert response.status_code==200 and seen==[ACTOR]
    assert service.identity.get() is None


def test_bot_commands_preserve_draft_and_do_not_accept_claimed_owner(monkeypatch):
    conv={'sender':'bot','peer':'1001','state':{**initial_state('en'),'draft':'Draft kept','stage':'collect','consented':True}}
    seen=[]
    monkeypatch.setattr(tracking,'list_owned',lambda conn,actor,page:seen.append(actor) or [])
    state=tracking.bot_command(None,conv,{'Body':'/mycomplaints','peer':'9999'})
    assert state['draft']=='Draft kept' and state['stage']=='collect'
    assert seen[0]['peer']=='1001'
    def deny(*args,**kwargs): raise HTTPException(404,'not found')
    monkeypatch.setattr(tracking,'owned_tracking',deny)
    state=tracking.bot_command(None,conv,{'Body':'/track JS-9999'})
    assert 'not found in your account' in state['prompt']
    assert 'JS-9999' not in state['prompt']


def test_owner_sql_is_scoped_by_both_user_and_bot():
    conn=MagicMock()
    cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value=None
    with pytest.raises(HTTPException) as exc:
        service.check_owner(conn,ACTOR,public_id='JS-9999')
    assert exc.value.status_code==404
    assert cur.execute.call_args.args[1]==('test-bot','1001','JS-9999')


def test_login_code_is_hashed_and_not_a_user_selected_identity():
    conn=MagicMock()
    code=service.issue_login_code(conn,ACTOR)
    assert len(code)>=32
    calls=conn.cursor.return_value.__enter__.return_value.execute.call_args_list
    assert calls[-1].args[1]==(service.digest(code),'test-bot','1001')
    assert code not in str(calls)


def test_expired_or_forged_bearer_session_denied(client,monkeypatch):
    conn=MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value=None
    @contextmanager
    def tx(): yield conn
    monkeypatch.setattr(service,'get_conn',tx)
    assert client.get('/citizen/complaints',headers={'Authorization':'Bearer forged'}).status_code==401


def test_database_two_users_single_use_login_and_private_tracking(monkeypatch):
    if os.environ.get('JANSAHAYAK_DB_TESTS')!='1': pytest.skip('Opt-in PostgreSQL ownership test')
    import psycopg
    from psycopg.rows import dict_row
    from app.intake import sessions
    from app.core.llm import register_mock
    from app.intake.schemas import FollowUp,Extraction,Issue
    conn=psycopg.connect(settings.database_url,row_factory=dict_row,connect_timeout=10)
    conn.execute('BEGIN')
    from pathlib import Path
    conn.execute(Path('db/migrations/013_private_tracking.sql').read_text())
    @contextmanager
    def tx():
        with conn.transaction(): yield conn
    monkeypatch.setattr(service,'get_conn',tx)
    monkeypatch.setattr(router,'get_conn',tx)
    from app.intake import router as intake
    monkeypatch.setattr(intake,'get_conn',tx)
    monkeypatch.setattr(settings,'llm_provider','mock')
    monkeypatch.setattr(settings,'embeddings_mode','fake')
    register_mock(FollowUp,lambda _:FollowUp(complete=True,language='en'))
    register_mock(Extraction,lambda _:Extraction(issues=[Issue(category='road_damage',sub_type='pothole',urgency='normal',summary='Synthetic private tracking test',confidence=.99)],language='en',overall_confidence=.99))
    try:
        # Create genuine complaints using each owner's authenticated identity.
        refs=[]
        for peer in ['private-test-a-'+uuid.uuid4().hex,'private-test-b-'+uuid.uuid4().hex]:
            actor={**ACTOR,'peer':peer}
            token=service.identity.set(actor)
            try:
                result=sessions.start(conn,'Synthetic private tracking pothole for two days',lat=26.5,lng=80.3,input_mode='text')
                refs.append((actor,result['public_id'],result['session_id']))
            finally: service.identity.reset(token)
        a,b=refs
        client=TestClient(app)
        code=service.issue_login_code(conn,a[0])
        signed=client.post('/auth/telegram',json={'code':code})
        assert signed.status_code==200
        assert client.post('/auth/telegram',json={'code':code}).status_code==401
        headers={'Authorization':'Bearer '+signed.json()['token']}
        listed=client.get('/citizen/complaints',headers=headers)
        assert [g['public_id'] for g in listed.json()]==[a[1]]
        assert client.get('/citizen/complaints/'+b[1],headers=headers).status_code==404
        own=client.get('/citizen/complaints/'+a[1],headers=headers)
        assert own.status_code==200,own.text
        assert b[1] not in own.text and 'parent_public_id' not in own.text
        assert client.get('/intake/'+b[2],headers=headers).status_code==404
        task=conn.execute('SELECT id FROM tasks WHERE grievance_id=(SELECT id FROM grievances WHERE public_id=%s) LIMIT 1',(b[1],)).fetchone()['id']
        assert client.post(f'/tasks/{task}/citizen-confirm',json={'resolved':False},headers=headers).status_code==404
        assert client.get('/audit',headers=headers).status_code==403
        assert client.post('/auth/logout',headers=headers).status_code==200
        assert client.get('/citizen/complaints',headers=headers).status_code==401
    finally:
        conn.rollback();conn.close()


def test_ping_is_local_preserves_draft_and_distinguishes_accounts(monkeypatch):
    monkeypatch.setattr(settings,'telegram_bot_token','synthetic-diagnostic-secret')
    monkeypatch.setattr(tracking,'list_owned',lambda *args:pytest.fail('Ping must not fetch complaints'))
    conv={'sender':'bot','peer':'123456789','state':{'stage':'intake','draft':'Existing draft','session_id':'existing'}}
    result=tracking.bot_command(None,conv,{'Body':'/ping'})
    assert result['stage']=='intake' and result['draft']=='Existing draft' and result['session_id']=='existing'
    first=tracking.account_marker('bot','123456789')
    second=tracking.account_marker('bot','9876543210123')
    assert first!=second and first==tracking.account_marker('bot','123456789')
    assert first in result['prompt'] and '123456789' not in result['prompt']
    assert 'prompt' not in conv['state']


def test_complaint_list_and_help_never_invent_another_reference(monkeypatch):
    from app.channels import service as channels
    import re
    conv={'sender':'bot','peer':'owner','state':{'stage':'done','public_id':'JS-1172'}}
    monkeypatch.setattr(tracking,'list_owned',lambda *args:[{'public_id':'JS-1172','status':'open','created_at':'2026-12-09'}])
    result=tracking.bot_command(None,conv,{'Body':'/mycomplaints'})
    assert set(re.findall(r'JS-\d+',result['prompt']))=={'JS-1172'}
    assert '/track JS-1172' in result['prompt']
    monkeypatch.setattr(tracking,'list_owned',lambda *args:[])
    empty=tracking.bot_command(None,conv,{'Body':'/mycomplaints'})
    usage=tracking.bot_command(None,conv,{'Body':'/track'})
    help_state=channels.advance(None,conv['state'],'telegram',{'Body':'help'})
    for state in [empty,usage,help_state]:
        assert not re.search(r'JS-\d+',state['prompt'])
