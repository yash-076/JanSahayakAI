"""Opt-in PostgreSQL workflow tests. All synthetic rows are rolled back."""
import os
from contextlib import contextmanager
from datetime import timedelta

import psycopg
import pytest
from psycopg.rows import dict_row
from fastapi.testclient import TestClient

from app.core.config import settings
from app.intake.schemas import Extraction, Issue
from app.main import app
from app.routing.service import create_grievance, get_grievance_by_public_id
from app.resolution.service import close_due, resolution_status
import app.resolution.router as resolution
import app.resolution.service as policy
import app.verification.router as verification
import app.intelligence.router as intelligence
import app.intake.router as intake

pytestmark = pytest.mark.skipif(os.environ.get('JANSAHAYAK_DB_TESTS') != '1', reason='Opt-in migrated PostgreSQL database test')


@pytest.fixture
def workflow_db(monkeypatch):
    monkeypatch.setattr(settings, 'embeddings_mode', 'fake')
    # Avoid holding the live worker's advisory lock during the rollback-only suite.
    monkeypatch.setattr(policy, 'WORKFLOW_LOCK', 69452199)
    conn = psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=10)
    @contextmanager
    def transaction():
        with conn.transaction():
            yield conn
    for module in [resolution, verification, intelligence, intake]:
        monkeypatch.setattr(module, 'get_conn', transaction)
    def report(urgency='normal', precision='pin', lat=24.50321, extra=False):
        issues = [Issue(category='water_supply',sub_type='no_water',urgency=urgency,
                        summary='Synthetic identical water supply outage for duplicate workflow test',confidence=.99)]
        if extra:
            issues.append(Issue(category='power_fault',sub_type='pole',urgency='normal',summary='Synthetic separate electric pole issue',confidence=.99))
        extraction=Extraction(issues=issues,language='en',overall_confidence=.99)
        monkeypatch.setattr('app.routing.service.extract',lambda *args,**kwargs:extraction)
        result=create_grievance(conn,'Synthetic water supply complaint',lat=lat,lng=83.50321,
            location_text='Synthetic test site',location_resolution={'source':'manual_pin','precision':precision})
        return result, result['tasks'][0]['id']
    try:
        assert conn.execute("SELECT to_regclass('resolution_requests') AS name").fetchone()['name']
        if conn.execute("SELECT 1 FROM resolution_requests WHERE status='pending' LIMIT 1").fetchone():
            pytest.skip('Use an isolated demo DB without pending real resolution requests')
        yield conn, report, TestClient(app)
    finally:
        conn.rollback()
        conn.close()


def test_duplicate_parent_frequency_priority_and_dual_confirmation(workflow_db):
    conn,report,client=workflow_db
    first,root=report()
    before=conn.execute('SELECT priority_score FROM tasks WHERE id=%s',(root,)).fetchone()['priority_score']
    second,child=report(urgency='high')
    third,child2=report()
    status=resolution_status(conn,child)
    assert status['root_task_id']==root and status['report_count']==3
    parent=conn.execute('SELECT urgency,priority_score,priority_breakdown FROM tasks WHERE id=%s',(root,)).fetchone()
    assert parent['urgency']=='high' and parent['priority_score']>before
    assert parent['priority_breakdown']['duplicate_bonus']==1
    assert get_grievance_by_public_id(conn,second['public_id'])['duplicate_parent_public_id']==first['public_id']
    # Citizen approval before the officer's approval cannot close anything.
    assert client.post(f'/tasks/{root}/citizen-confirm',json={'resolved':True}).json()['outcome']=='review'
    assert close_due(conn,now=conn.execute("SELECT now()+interval '3 days' AS at").fetchone()['at'])['closed_groups']==0
    payload={'officer':'synthetic_officer','note':'Water supply restored and checked on site.'}
    assert client.post(f'/tasks/{child}/officer-resolved',json=payload).status_code==409
    r=client.post(f'/tasks/{root}/officer-resolved',json=payload)
    assert r.status_code==200,r.text
    request=r.json()['resolution']
    again=client.post(f'/tasks/{root}/officer-resolved',json=payload).json()['resolution']
    assert again['id']==request['id'] and again['due_at']==request['due_at']
    req=resolution_status(conn,root)['request']
    assert req['due_at']-req['opened_at']==timedelta(hours=48)
    assert client.post(f'/tasks/{child}/citizen-confirm',json={'resolved':True}).json()['outcome']=='review'
    assert client.post(f'/tasks/{root}/citizen-confirm',json={'resolved':True}).json()['outcome']=='approve'
    for reference in [first,second,third]:
        assert get_grievance_by_public_id(conn,reference['public_id'])['status']=='closed'
    # A linked reporter can dispute even after closure; the entire group reopens.
    assert client.post(f'/tasks/{child2}/citizen-confirm',json={'resolved':False}).json()['outcome']=='reopen'
    assert all(row['status']=='reopened' for row in conn.execute('SELECT status FROM tasks WHERE id=ANY(%s)',([root,child,child2],)).fetchall())
    assert client.post(f'/tasks/{root}/citizen-confirm',json={'resolved':True}).json()['outcome']=='review'
    # Fresh officer approval starts a new request and exact 48-hour boundary applies.
    assert client.post(f'/tasks/{root}/officer-resolved',json=payload).status_code==200
    req=resolution_status(conn,root)['request']
    assert close_due(conn,now=req['due_at']-timedelta(seconds=1))['closed_groups']==0
    assert close_due(conn,now=req['due_at'])['task_ids']==[root]
    assert resolution_status(conn,child)['request']['status']=='auto_closed'
    # A fresh incident after closure must not be swallowed by an old resolved group.
    fresh,newroot=report()
    assert not resolution_status(conn,newroot)['is_duplicate']


def test_new_duplicate_cancels_approval_disputes_and_independent_departments(workflow_db):
    conn,report,client=workflow_db
    first,root=report(lat=24.60321)
    payload={'officer':'synthetic_officer','note':'Repair finished; awaiting citizen response.'}
    client.post(f'/tasks/{root}/officer-resolved',json=payload).raise_for_status()
    original_request=resolution_status(conn,root)['request']
    second,child=report(lat=24.60321,extra=True)
    state=resolution_status(conn,root)
    assert state['request']['status']=='cancelled' and state['task_status']=='reopened'
    assert close_due(conn,now=original_request['due_at'])['closed_groups']==0
    client.post(f'/tasks/{root}/officer-resolved',json=payload).raise_for_status()
    req=resolution_status(conn,root)['request']
    client.post(f'/tasks/{child}/citizen-confirm',json={'resolved':False}).raise_for_status()
    assert resolution_status(conn,root)['request']['status']=='rejected'
    assert close_due(conn,now=req['due_at'])['closed_groups']==0
    client.post(f'/tasks/{root}/officer-resolved',json=payload).raise_for_status()
    client.post(f'/tasks/{root}/citizen-confirm',json={'resolved':True}).raise_for_status()
    data=get_grievance_by_public_id(conn,second['public_id'])
    assert next(t for t in data['tasks'] if t['id']==child)['status']=='closed'
    assert data['status']!='closed' # Separate ELEC work is still outstanding.
    assert next(t for t in data['tasks'] if t['department']=='ELEC')['status']!='closed'


def test_coarse_matches_require_review_and_manual_merge_keeps_oldest(workflow_db):
    conn,report,client=workflow_db
    first,root=report(precision='area',lat=24.70321)
    second,child=report(precision='area',lat=24.70321)
    assert not resolution_status(conn,child)['is_duplicate']
    payload={'parent_task_id':child,'officer':'synthetic_officer','note':'Reviewed location and confirmed these reports describe the same outage.'}
    # Even when the selected target is newer, the earliest report remains parent.
    response=client.post(f'/tasks/{root}/duplicate',json=payload)
    assert response.status_code==200,response.text
    assert response.json()['root_task_id']==root
    assert client.post(f'/tasks/{root}/duplicate',json=payload).json()['existing']
    assert resolution_status(conn,child)['parent_public_id']==first['public_id']
    assert client.post(f'/tasks/{root}/duplicate',json={**payload,'parent_task_id':root}).status_code==409
    third,other=report(precision='area',lat=24.80321,extra=True)
    electric=third['tasks'][1]['id']
    assert client.post(f'/tasks/{electric}/duplicate',json={**payload,'parent_task_id':root}).status_code==409
    assert client.post(f'/tasks/{child}/workflow',json={'officer':'synthetic_officer','note':'Changed progress','status':'in_progress'}).status_code==409
    client.post(f'/tasks/{root}/officer-resolved',json={'officer':'synthetic_officer','note':'Repair checked'}).raise_for_status()
    assert client.post(f'/tasks/{child}/reroute',json={'officer':'synthetic_officer','department_code':'PWD'}).status_code==400
    client.post(f'/tasks/{root}/reroute',json={'officer':'synthetic_officer','department_code':'PWD'}).raise_for_status()
    assert resolution_status(conn,root)['request']['status']=='cancelled'
    assert {r['department_code'] for r in conn.execute('SELECT department_code FROM tasks WHERE id=ANY(%s)',([root,child],)).fetchall()}=={'PWD'}
