"""Opt-in end-to-end Twilio/worker test; external delivery is mocked and records roll back."""
import os
from contextlib import contextmanager
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import httpx
import psycopg
from psycopg.rows import dict_row
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings
from app.core.errors import AIServiceUnavailable
from app.core.llm import register_mock
from app.intake.schemas import Extraction, Issue, SupportingAction, FollowUp
from app.channels import router, service, worker
from tests.test_channels import configured, signed, ACCOUNT, WA, PEER, CALL


@pytest.mark.skipif(os.environ.get('JANSAHAYAK_DB_TESTS') != '1', reason='Opt-in migrated demo PostgreSQL test')
def test_signed_whatsapp_and_voice_use_one_durable_pipeline(configured, monkeypatch):
    monkeypatch.setattr(settings,'llm_provider','mock')
    monkeypatch.setattr(settings,'embeddings_mode','fake')
    text='Synthetic channel test: the water main is leaking and has washed away the road.'
    register_mock(FollowUp,lambda _:FollowUp(complete=True,language='en'))
    register_mock(Extraction,lambda _:Extraction(issues=[Issue(category='water_leak',sub_type='water_main',urgency='high',summary=text,confidence=.95,supporting_actions=[SupportingAction(category='road_damage',summary='Restore damaged road',reason='The leaking pipe washed away the road.',evidence='washed away the road',confidence=.95)])],language='en',overall_confidence=.95))
    candidate={'lat':26.85,'lng':80.94,'source':'confirmed_geocoder','precision':'area','label':'Hazratganj, Lucknow','provider':'Photon','query':'Hazratganj','osm_id':'test'}
    monkeypatch.setattr(service,'resolve_location',lambda *args:{'candidates':[candidate]})
    monkeypatch.setattr(service,'download_media',lambda *args:(b'test wav','audio/wav'))
    monkeypatch.setattr(service,'transcribe',lambda *args:{'text':text,'language':'en','confidence':.95})
    audio=b'RIFF'+b'\0'*4+b'WAVEtest'
    monkeypatch.setattr(worker,'synthesize',lambda *args:audio)
    sent=[]
    def send(*args):
        sent.append(args)
        return 'SM'+f'{len(sent)+1000:032x}'
    monkeypatch.setattr(worker,'send_whatsapp',send)
    conn=psycopg.connect(settings.database_url,row_factory=dict_row,connect_timeout=10)
    conn.execute('BEGIN')
    @contextmanager
    def tx():
        with conn.transaction():
            yield conn
    monkeypatch.setattr(router,'get_conn',tx)
    monkeypatch.setattr(worker,'get_conn',tx)
    client=TestClient(app)
    counter=0
    def message(body='',**extra):
        nonlocal counter
        counter+=1
        fields={'From':PEER,'To':WA,'MessageSid':'SM'+f'{counter:032x}','Body':body,**extra}
        result=signed(client,'/webhooks/twilio/whatsapp',fields)
        assert result.status_code==200,result.text
        return fields
    def wa_state():
        return conn.execute("SELECT * FROM channel_conversations WHERE channel='whatsapp' AND external_key=%s",(PEER,)).fetchone()
    def call_state():
        return conn.execute("SELECT * FROM channel_conversations WHERE channel='voice' AND external_key=%s",(CALL,)).fetchone()
    voice_fields={'From':'+15555550101','To':'+15555550100','CallSid':CALL}
    try:
        if conn.execute("SELECT count(*) AS n FROM channel_events WHERE status='queued'").fetchone()['n'] or conn.execute("SELECT count(*) AS n FROM channel_outbox WHERE status='pending'").fetchone()['n']:
            pytest.skip('Existing channel work must be processed outside this isolated test')
        first=message(text)
        assert signed(client,'/webhooks/twilio/whatsapp',first).status_code==200
        assert conn.execute('SELECT count(*) AS n FROM channel_events').fetchone()['n']==1
        assert worker.process_one()
        assert wa_state()['state']['stage']=='consent'
        assert worker.deliver_one() and len(sent)==1
        message('AGREE');assert worker.process_one()
        assert wa_state()['state']['stage']=='location_choice'
        assert not wa_state()['state'].get('public_id')
        assert worker.deliver_one()
        selected=message('1')
        assert worker.process_one()
        state=wa_state()['state']
        assert state['stage']=='done'
        first_reference=state['public_id']
        grievance=conn.execute('SELECT id, channel, location_resolution FROM grievances WHERE public_id=%s',(first_reference,)).fetchone()
        assert grievance['channel']=='whatsapp' and grievance['location_resolution']['precision']=='area'
        tasks=conn.execute('SELECT department_code FROM tasks WHERE grievance_id=%s',(grievance['id'],)).fetchall()
        assert {t['department_code'] for t in tasks}=={'PWD','WATER'}
        assert worker.deliver_one()
        assert signed(client,'/webhooks/twilio/whatsapp',selected).status_code==200
        assert not worker.process_one()
        # A later message cannot accidentally re-register the completed complaint.
        message('1');assert worker.process_one();assert worker.deliver_one()
        assert wa_state()['state']['public_id']==first_reference
        assert conn.execute('SELECT count(*) AS n FROM grievances WHERE raw_text=%s',(text,)).fetchone()['n']==1
        # Live call callbacks, with prerecorded audio only processed after consent.
        response=signed(client,'/webhooks/twilio/voice',voice_fields)
        assert response.status_code==200 and ET.fromstring(response.text).find('Record') is None
        response=signed(client,'/webhooks/twilio/voice/consent?attempt=1',{**voice_fields,'Digits':'2'})
        assert ET.fromstring(response.text).find('Record') is not None
        turn=call_state()['version']
        absent={**voice_fields,'RecordingSid':'RE'+'5'*32,'RecordingStatus':'absent'}
        assert signed(client,f'/webhooks/twilio/voice/recording?turn={turn}',absent).status_code==200
        assert worker.process_one() and call_state()['state']['stage']=='collect'
        turn=call_state()['version']
        recording={**voice_fields,'RecordingSid':'RE'+'3'*32,'RecordingStatus':'completed'}
        assert signed(client,f'/webhooks/twilio/voice/recording?turn={turn}',recording).status_code==200
        assert worker.process_one()
        assert call_state()['state']['stage']=='confirm_content'
        response=signed(client,f'/webhooks/twilio/voice/poll?turn={turn}&wait=0',voice_fields)
        play=ET.fromstring(response.text).find('Gather/Play')
        assert play is not None
        parsed=urlsplit(play.text)
        assert client.get(parsed.path+'?'+parsed.query).content==audio
        for expected in ['location_choice','done']:
            turn=call_state()['version']
            response=signed(client,f'/webhooks/twilio/voice/input?turn={turn}',{**voice_fields,'Digits':'1'})
            assert response.status_code==200
            assert worker.process_one()
            assert call_state()['state']['stage']==expected
        voice_reference=call_state()['state']['public_id']
        assert voice_reference!=first_reference
        assert conn.execute('SELECT channel FROM grievances WHERE public_id=%s',(voice_reference,)).fetchone()['channel']=='phone_call'
        assert not conn.execute("SELECT 1 FROM channel_outbox o JOIN channel_conversations c ON c.id=o.conversation_id WHERE c.channel='voice'").fetchone()
        assert signed(client,'/webhooks/twilio/voice/recording?turn=1',recording).status_code==200
        assert not worker.process_one()
        # A timed-out outbound message is not blindly sent twice.
        message('my reference');assert worker.process_one()
        attempts=[]
        def ambiguous(*args):
            attempts.append(args);raise httpx.ReadTimeout('synthetic timeout')
        monkeypatch.setattr(worker,'send_whatsapp',ambiguous)
        assert worker.deliver_one()
        assert not worker.deliver_one() and len(attempts)==1
        outbox=conn.execute("SELECT * FROM channel_outbox WHERE status='unknown'").fetchone()
        assert outbox
        status_fields={'From':WA,'To':PEER,'MessageSid':'SM'+'4'*32,'MessageStatus':'delivered'}
        assert signed(client,'/webhooks/twilio/message-status/'+str(outbox['id']),status_fields).status_code==200
        assert signed(client,'/webhooks/twilio/message-status/'+str(outbox['id']),{**status_fields,'MessageStatus':'sent'}).status_code==200
        assert conn.execute('SELECT status FROM channel_outbox WHERE id=%s',(outbox['id'],)).fetchone()['status']=='delivered'
        # Rollback a failure after task creation, then retry exactly once to register.
        monkeypatch.setattr(worker,'send_whatsapp',send)
        message('NEW');assert worker.process_one();assert worker.deliver_one()
        message(text);assert worker.process_one();assert worker.deliver_one()
        message('AGREE');assert worker.process_one();assert worker.deliver_one()
        assert wa_state()['state']['stage']=='location_choice'
        start=service.sessions.start
        def fail_after_create(*args,**kwargs):
            start(*args,**kwargs)
            raise AIServiceUnavailable('Synthetic transient failure')
        monkeypatch.setattr(service.sessions,'start',fail_after_create)
        message('1');assert worker.process_one()
        assert wa_state()['state']['stage']=='location_choice'
        assert conn.execute('SELECT count(*) AS n FROM grievances WHERE raw_text=%s',(text,)).fetchone()['n']==2
        queued=conn.execute("SELECT id, attempts FROM channel_events WHERE status='queued'").fetchone()
        assert queued['attempts']==1
        conn.execute('UPDATE channel_events SET available_at=now() WHERE id=%s',(queued['id'],))
        monkeypatch.setattr(service.sessions,'start',start)
        assert worker.process_one() and wa_state()['state']['stage']=='done'
        assert conn.execute('SELECT count(*) AS n FROM grievances WHERE raw_text=%s',(text,)).fetchone()['n']==3
        worker.tick_health()
        status=client.get('/channels/status').json()
        assert status['worker_healthy'] and status['queue']['processed']>=10
    finally:
        conn.rollback()
        conn.close()
