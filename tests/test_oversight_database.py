"""Rollback-only PostgreSQL check for durable windows, findings and inspections."""
import os
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
import psycopg
from psycopg.rows import dict_row
import pytest
from app.core.config import settings
from app.rootcause.hypothesis import RootCauseHypothesis
from app.oversight import service
from app.oversight.router import InspectionUpdate
from tests.test_oversight import row


@pytest.mark.skipif(os.environ.get('JANSAHAYAK_DB_TESTS')!='1',reason='Opt-in migrated demo database test')
def test_scheduled_windows_manual_preview_and_inspection_history(monkeypatch):
    conn=psycopg.connect(settings.database_url,row_factory=dict_row,connect_timeout=10)
    @contextmanager
    def transaction():
        with conn.transaction():yield conn
    monkeypatch.setattr(service,'get_conn',transaction)
    monkeypatch.setattr(service,'JOB_LOCK',8645099)
    now=datetime.now(timezone.utc)
    try:
        if conn.execute("SELECT 1 FROM rca_runs WHERE status IN ('queued','running') LIMIT 1").fetchone():
            pytest.skip('Wait for the active live analysis to finish; test does not modify its job')
        conn.execute("UPDATE rca_schedule SET enabled=TRUE,next_due_at=%s,retry_after=NULL WHERE id=1",(now-timedelta(days=46),))
        queued=service.enqueue(conn,'scheduled',now)['run']
        assert queued['window_end']-queued['window_start']==timedelta(days=45)
        assert service.enqueue(conn,'manual',now)['existing']
        run=service.claim(conn)
        assert run['id']==queued['id'] and run['status']=='running'
        def synthetic(start=None,end=None):
            return [row(i,created_at=end-timedelta(days=2),summary='Synthetic repeated failure; call 9876543210') for i in range(1,4)] + [row(i,created_at=end-timedelta(days=50)) for i in range(10,13)]
        monkeypatch.setattr(service,'load_rows',lambda conn,start=None,end=None:synthetic(start,end))
        captured=[]
        def hypothesis(**kwargs):
            captured.extend(kwargs['masked_summaries'])
            return RootCauseHypothesis(probable_cause='A local service reliability issue requires inspection.',recommendation='Inspect repair logs and the site.',confidence=.6,caveats='Synthetic test; cause unverified.')
        monkeypatch.setattr(service,'draft',hypothesis)
        service.execute_run(run)
        state=service.read_state(conn,run['id'])
        assert state['run']['status']=='completed'
        assert state['run']['summary']['total']==3
        assert state['run']['summary']['hotspot_count']==1
        assert all('9876543210' not in text for text in captured)
        finding=state['findings'][0]
        assert finding['facts']['previous_reports']==3
        assert finding['inspection_status']=='requested' and finding['authority_level']==2
        assert state['schedule']['next_due_at']==run['window_end']+timedelta(days=45)
        # Same area in the next automatic window reuses an already active inspection.
        second=service.claim(conn)
        assert second['window_start']==run['window_end']
        service.execute_run(second)
        second_state=service.read_state(conn,second['id'])
        second_finding=second_state['findings'][0]
        assert second_finding['inspection_id']==finding['inspection_id']
        assert second_finding['facts']['prior_inspections']
        before=second_state['schedule']['next_due_at']
        manual=service.enqueue(conn,'manual',now)['run']
        assert manual['window_end']==now
        assert service.read_state(conn,manual['id'])['schedule']['next_due_at']==before
        claimed=service.claim(conn)
        # Provider failure still produces an honestly labelled advisory report.
        monkeypatch.setattr(service,'draft',lambda **kwargs: (_ for _ in ()).throw(RuntimeError('synthetic provider failure')))
        service.execute_run(claimed)
        fallback=service.read_state(conn,claimed['id'])
        assert fallback['findings'][0]['hypothesis']['source']=='rules_based_fallback'
        assert fallback['run']['summary']['rules_based_findings']==1
        assert fallback['schedule']['next_due_at']==before
        scheduled=service.update_inspection(conn,finding['inspection_id'],InspectionUpdate(status='scheduled',authority_level=3,officer='synthetic_authority',note='Inspection arranged.',scheduled_for=now+timedelta(days=1)))
        updated=service.update_inspection(conn,finding['inspection_id'],InspectionUpdate(status='completed',authority_level=3,officer='synthetic_authority',note='Site inspected. Contact 9876543210 masked.'))
        assert updated['status']=='completed' and updated['authority_level']==3
        assert '9876543210' not in updated['note']
        assert 'location' not in updated
        assert updated['scheduled_for']==scheduled['scheduled_for']
        # Stale leases recover without advancing or wedging the schedule.
        stale=service.enqueue(conn,'manual',now)['run']
        conn.execute("UPDATE rca_runs SET status='running',lease_until=now()-interval '1 minute' WHERE id=%s",(stale['id'],))
        recovered=service.enqueue(conn,'manual',now)
        assert recovered['run']['id']!=stale['id']
        assert conn.execute('SELECT status FROM rca_runs WHERE id=%s',(stale['id'],)).fetchone()['status']=='failed'
    finally:
        conn.rollback()
        conn.close()
