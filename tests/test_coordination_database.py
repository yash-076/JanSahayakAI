"""Opt-in PostgreSQL routing test; rolls back all synthetic records.

Run JANSAHAYAK_DB_TESTS=1 EMBEDDINGS=fake python -m pytest tests/test_coordination_database.py
against a migrated demo database. Never points at production automatically.
"""
import os
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings
from app.intake.schemas import Extraction, Issue, SupportingAction
from app.routing.service import create_grievance
import app.routing.router as routing
import app.intake.router as intake
import app.intelligence.router as intelligence


@pytest.mark.skipif(os.environ.get("JANSAHAYAK_DB_TESTS") != "1", reason="Opt-in test requires a migrated demo PostgreSQL database")
def test_transactional_multi_department_routing(monkeypatch):
    text = 'Synthetic integration test: a water main is leaking and has washed away the road.'
    extraction = Extraction(issues=[Issue(category='water_leak', sub_type='water_main', urgency='high', summary=text, confidence=.95, routing_reason='Repair the leaking water main.', supporting_actions=[SupportingAction(category='road_damage', summary='Restore the washed away road after the leak is repaired.', reason='The water leak has damaged the road.', evidence='washed away the road', confidence=.95)])], language='en', overall_confidence=.95)
    monkeypatch.setattr('app.routing.service.extract', lambda *args, **kwargs: extraction)
    monkeypatch.setattr(settings, 'embeddings_mode', 'fake')
    conn = psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=10)
    conn.execute('BEGIN')
    @contextmanager
    def transaction():
        with conn.transaction():
            yield conn
    for module in [routing, intake, intelligence]:
        monkeypatch.setattr(module, 'get_conn', transaction)
    try:
        result = create_grievance(conn, text, lat=26.8475, lng=80.9432, location_text='Hazratganj, Lucknow', location_resolution={'source':'confirmed_geocoder','precision':'area'})
        assert result['departments'] == ['PWD','WATER'], result
        original, support = result['tasks']
        assert support['related_task_id'] == original['id']
        client = TestClient(app)
        tid = original['id']
        payload = {'officer':'synthetic_district_officer','department_codes':['MC','ELEC','MC'],'reason':'Additional site cleanup and electrical inspection requested.'}
        r = client.post(f'/tasks/{tid}/refer-many', json=payload)
        assert r.status_code == 200, r.text
        assert r.json()['created'] == 2
        ids = [tid, support['id'], *(task['id'] for task in r.json()['tasks'])]
        r = client.post(f'/tasks/{tid}/refer-many', json=payload)
        assert (r.json()['created'],r.json()['reused']) == (0,2), r.text
        # A batch must not partially allocate WCD when the second desk is invalid.
        r = client.post(f'/tasks/{tid}/refer-many', json={**payload,'department_codes':['WCD','NONEXISTENT']})
        assert r.status_code == 400, r.text
        data = client.get('/grievance/'+result['public_id']).json()
        assert data['departments'] == ['ELEC','MC','PWD','WATER'], data
        assert len(data['tasks']) == 4
        for code in data['departments']:
            queue = client.get('/tasks?department='+code).json()
            assert any(item['id'] in ids and item['department'] == code for item in queue)
        upward = {'officer':'synthetic_district_officer','reason':'Urgent multi-department coordination','target_level':2}
        r = client.post(f'/tasks/{tid}/escalate', json=upward)
        assert r.status_code == 200 and r.json()['escalation_level'] == 2, r.text
        assert any(item['id'] == tid for item in client.get('/escalated?level=2').json())
        assert client.post(f'/tasks/{tid}/escalate',json={**upward,'target_level':1}).status_code == 400
        assert client.post(f'/tasks/{tid}/escalate',json={**upward,'target_level':3}).status_code == 200
        events = client.get('/grievance/'+result['public_id']+'/timeline').json()
        assert {'auto_department_routed','referred','referral_reused','manual_escalated'} <= {event['action'] for event in events}
        # Exercise database closure trigger; the application still requires verified closure.
        for index, task_id in enumerate(ids):
            conn.execute("UPDATE tasks SET status = 'closed' WHERE id = %s", (task_id,))
            parent = conn.execute('SELECT status FROM grievances WHERE public_id = %s',(result['public_id'],)).fetchone()
            assert (parent['status'] == 'closed') == (index == len(ids)-1)
        assert client.post(f'/tasks/{tid}/refer-many',json=payload).status_code == 400
        assert client.post(f'/tasks/{tid}/escalate',json=upward).status_code == 400
        print('PASS: automatic WATER + PWD routing; MC/ELEC queues; repeated-referral reuse; invalid-batch rollback; selected higher authorities; audit timeline; closure waits for all four tasks.', flush=True)
    finally:
        conn.rollback()
        conn.close()


@pytest.mark.skipif(os.environ.get('JANSAHAYAK_DB_TESTS') != '1', reason='Opt-in migrated demo PostgreSQL test')
def test_flood_damaged_pole_creates_electricity_and_water_work(monkeypatch):
    from app.routing.service import get_grievance_by_public_id
    text='Electricity pole has fallen due to flood and has been lying there since the day before yesterday'
    extraction=Extraction(issues=[Issue(category='power_fault',sub_type='fallen_pole',urgency='high',summary='Fallen pole awaiting inspection for two days',confidence=.95,
        supporting_actions=[SupportingAction(category='flooding',summary='Assess flood impact and coordinate safe access to the fallen pole',reason='Explicit flood-caused infrastructure damage; current water conditions require assessment.',evidence='due to flood',confidence=.95)])],language='en',overall_confidence=.95)
    monkeypatch.setattr('app.routing.service.extract',lambda *args,**kwargs:extraction)
    monkeypatch.setattr(settings,'embeddings_mode','fake')
    conn=psycopg.connect(settings.database_url,row_factory=dict_row,connect_timeout=10)
    try:
        mapping=conn.execute("SELECT department_code FROM category_map WHERE category='flooding'").fetchone()
        assert mapping and mapping['department_code']=='WATER', 'Apply migration008 to the demo database first'
        result=create_grievance(conn,text,lat=26.85,lng=80.94,location_resolution={'source':'confirmed_geocoder','precision':'area','label':'Synthetic test area'})
        assert result['departments']==['ELEC','WATER']
        complaint=get_grievance_by_public_id(conn,result['public_id'])
        assert {item['category'] for item in complaint['tasks']}=={'power_fault','flooding'}
        primary=next(item for item in complaint['tasks'] if item['department']=='ELEC')
        support=next(item for item in complaint['tasks'] if item['department']=='WATER')
        assert support['related_task_id']==primary['id']
        assert support['routing_role']=='support' and support['routing_reason']
        assert not complaint['needs_review']
        assert not any(item['category'] in {'water_supply','water_leak'} for item in complaint['tasks'])
    finally:
        conn.rollback()
        conn.close()
