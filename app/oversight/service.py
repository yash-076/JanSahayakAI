"""Durable RCA jobs. Provider calls run outside DB transactions and schedule locks."""
from datetime import datetime, timedelta, timezone
from psycopg.types.json import Jsonb

from app.core.db import get_conn, audit
from app.core.config import settings
from app.intake.masking import mask_pii
from app.rootcause.hypothesis import draft
from app.oversight.analytics import reports_by_department, complaint_points, summary, hotspots

WINDOW_DAYS = 45
JOB_LOCK = 8645001


def load_rows(conn, start=None, end=None):
    with conn.cursor() as cur:
        cur.execute("""SELECT t.id AS task_id, t.grievance_id, t.category, t.department_code,
            t.status, t.urgency, t.duplicate_of_task_id, t.summary, t.sla_due_at, t.resolved_at,
            g.public_id, g.created_at, g.location_text, g.district, g.location_resolution, g.channel,
            ST_Y(g.location::geometry) AS lat, ST_X(g.location::geometry) AS lng
            FROM tasks t JOIN grievances g ON g.id=t.grievance_id
            WHERE (%s::timestamptz IS NULL OR g.created_at >= %s)
              AND (%s::timestamptz IS NULL OR g.created_at < %s)
            ORDER BY g.created_at,g.id,t.id""", (start,start,end,end))
        return list(cur.fetchall())


def dashboard(conn, days=0):
    now=datetime.now(timezone.utc)
    rows=load_rows(conn, now-timedelta(days=days) if days else None, now)
    points=complaint_points(rows)
    for p in points:
        # Address labels can contain contact details supplied in an older report.
        p['location_text']=mask_pii(p.get('location_text') or '')[0]
    return {'points':points, 'analysis':summary(rows,now), 'generated_at':now,'cohort_days':days,
            'note':'All complaint references are retained, including duplicates. Department counts are distinct complaint/desk pairs and may overlap. Status is current, not proof of field repair. Map excludes missing pins; approximate locations are labelled.'}


def _lock(conn):
    conn.execute('SELECT pg_advisory_xact_lock(%s)',(JOB_LOCK,))


def enqueue(conn, trigger='manual', now=None):
    ref=now or datetime.now(timezone.utc)
    _lock(conn)
    # A crashed worker cannot leave the schedule permanently wedged.
    conn.execute("UPDATE rca_runs SET status='failed', completed_at=now(),error_code='worker_lease_expired' WHERE status='running' AND lease_until < %s",(ref,))
    active=conn.execute("SELECT * FROM rca_runs WHERE status IN ('queued','running') ORDER BY id LIMIT 1").fetchone()
    if active:return {'run':active,'existing':True}
    schedule=conn.execute('SELECT * FROM rca_schedule WHERE id=1 FOR UPDATE').fetchone()
    if trigger=='scheduled':
        if not schedule['enabled'] or schedule['next_due_at']>ref or (schedule['retry_after'] and schedule['retry_after']>ref):return None
        end=schedule['next_due_at']
    else:end=ref
    run=conn.execute("INSERT INTO rca_runs(trigger,window_start,window_end) VALUES (%s,%s,%s) RETURNING *",(trigger,end-timedelta(days=WINDOW_DAYS),end)).fetchone()
    audit(conn,'admin' if trigger=='manual' else 'system','rca_queued','rca_run',str(run['id']),{'trigger':trigger,'window_start':run['window_start'].isoformat(),'window_end':end.isoformat()})
    return {'run':run,'existing':False}


def claim(conn):
    _lock(conn)
    conn.execute('UPDATE rca_schedule SET worker_seen_at=now() WHERE id=1')
    enqueue(conn,'scheduled')
    run=conn.execute("SELECT * FROM rca_runs WHERE status='queued' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED").fetchone()
    if not run:return None
    return conn.execute("UPDATE rca_runs SET status='running',started_at=now(),lease_until=now()+interval '5 minutes' WHERE id=%s RETURNING *",(run['id'],)).fetchone()


def fallback_hypothesis(reason):
    return {'probable_cause':'Repeated local reports indicate a service reliability hotspot; the physical root cause has not been established.',
            'recommendation':'A department engineer should inspect the site, reconcile repair records and assess a permanent fix with the district authority.',
            'confidence':None,'caveats':reason+' Complaint proximity does not prove a shared asset or cause.', 'source':'rules_based_fallback'}


def execute_run(run):
    with get_conn() as conn:
        rows=load_rows(conn,run['window_start']-timedelta(days=WINDOW_DAYS),run['window_end'])
    current=[r for r in rows if r['created_at']>=run['window_start']]
    previous=[r for r in rows if r['created_at']<run['window_start']]
    findings=hotspots(reports_by_department(current),reports_by_department(previous),settings.rca_radius_m,settings.rca_min_reports)
    advisory_count=0
    for finding in findings:
        finding['location_label']=mask_pii(finding['location_label'])[0]
        texts=[mask_pii(text)[0] for text in finding.pop('masked_summaries')]
        try:
            hyp=draft(asset_ref=f"{finding['department']} hotspot at {finding['lat']:.5f},{finding['lng']:.5f}",
                      category=', '.join(finding['categories']),masked_summaries=texts,
                      repair_history=[{'current_reports':finding['report_count'],'previous_45_day_reports':finding['previous_reports'],
                                       'currently_closed_reports':finding['resolved'],'reopened_reports':finding['reopened'],
                                       'note':'Closure records are not verified engineering repair history.'}]).model_dump()
            hyp['source']='ai_advisory'
            advisory_count+=1
        except Exception:
            hyp=fallback_hypothesis('AI drafting was unavailable for this finding.')
        with get_conn() as conn:
            if not conn.execute("SELECT id FROM rca_runs WHERE id=%s AND status='running' FOR UPDATE",(run['id'],)).fetchone():
                raise RuntimeError('RCA job lease lost')
            prior=conn.execute("""SELECT i.id,i.status,i.authority_level,f.run_id AS source_run_id FROM rca_inspections i
                JOIN rca_findings f ON f.id=i.finding_id
                WHERE i.department_code=%s AND ST_DWithin(i.location,ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,%s)
                ORDER BY (i.status IN ('requested','scheduled')) DESC,i.created_at DESC,i.id DESC LIMIT 20""",
                (finding['department'],finding['lng'],finding['lat'],finding['radius_m'])).fetchall()
            finding['prior_inspections']=[dict(p) for p in prior if p['source_run_id'] != run['id']]
            finding['inspection_required'] |= bool(prior)
            saved=conn.execute("""INSERT INTO rca_findings(run_id,department_code,location,radius_m,priority_score,report_count,facts,hypothesis)
                VALUES (%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,%s,%s,%s,%s,%s) RETURNING id""",
                (run['id'],finding['department'],finding['lng'],finding['lat'],finding['radius_m'],finding['priority_score'],finding['report_count'],Jsonb(finding),Jsonb(hyp))).fetchone()
            if finding['inspection_required']:
                existing=next((p for p in prior if p['status'] in ('requested','scheduled')),None)
                if existing:inspection_id=existing['id']
                else:
                    inspection=conn.execute("""INSERT INTO rca_inspections(finding_id,department_code,location,reason)
                        VALUES (%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,%s) RETURNING id""",
                        (saved['id'],finding['department'],finding['lng'],finding['lat'],
                         f"Local hotspot: {finding['report_count']} reports, {finding['previous_reports']} in the prior window, {finding['unresolved']} unresolved. District-level inspection requested; cause unconfirmed.")).fetchone()
                    inspection_id=inspection['id']
                    audit(conn,'system','rca_inspection_requested','rca_inspection',str(inspection_id),{'finding_id':saved['id'],'authority_level':2})
                conn.execute('INSERT INTO rca_finding_inspections(finding_id,inspection_id) VALUES (%s,%s)',(saved['id'],inspection_id))
            audit(conn,'ai' if hyp['source']=='ai_advisory' else 'system','rca_finding_generated','rca_finding',str(saved['id']),{'run_id':run['id'],'department':finding['department'],'report_count':finding['report_count'],'hypothesis_source':hyp['source']})
            conn.execute("UPDATE rca_runs SET lease_until=now()+interval '5 minutes' WHERE id=%s AND status='running'",(run['id'],))
    metrics=summary(current,datetime.now(timezone.utc),trend_days=46,trend_end=run['window_end'])
    metrics.update({'hotspot_count':len(findings),'inspection_hotspots':sum(f['inspection_required'] for f in findings),
                    'radius_m':settings.rca_radius_m,'minimum_reports':settings.rca_min_reports,
                    'ai_advisory_findings':advisory_count,'rules_based_findings':len(findings)-advisory_count,'window_days':WINDOW_DAYS,'previous_window_reports':len(complaint_points(previous)),
                    'status_basis':'Current status at analysis time, for complaints registered within this window.',
                    'analysis_note':'All window complaints contribute to summary counts. Only precise geocoded reports with a responsible department can form spatial hotspots. Small/unlocated groups remain in counts.'})
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM rca_runs WHERE id=%s AND status='running' FOR UPDATE",(run['id'],)).fetchone():
            raise RuntimeError('RCA job lease lost')
        conn.execute("UPDATE rca_runs SET status='completed',completed_at=now(),lease_until=NULL,summary=%s WHERE id=%s",(Jsonb(metrics),run['id']))
        if run['trigger']=='scheduled':
            conn.execute("UPDATE rca_schedule SET next_due_at=%s,retry_after=NULL,last_completed_run_id=%s WHERE id=1",(run['window_end']+timedelta(days=WINDOW_DAYS),run['id']))
        audit(conn,'system','rca_completed','rca_run',str(run['id']),{'reports':metrics['total'],'hotspots':len(findings),'inspection_hotspots':metrics['inspection_hotspots']})


def fail_run(conn, run_id, error_code):
    changed=conn.execute("UPDATE rca_runs SET status='failed',completed_at=now(),error_code=%s,lease_until=NULL WHERE id=%s AND status='running' RETURNING id",(error_code,run_id)).fetchone()
    if not changed:return
    conn.execute("UPDATE rca_schedule SET retry_after=now()+interval '1 hour' WHERE id=1")
    audit(conn,'system','rca_failed','rca_run',str(run_id),{'error_code':error_code})


def read_state(conn, run_id=None):
    schedule=conn.execute('SELECT *,worker_seen_at >= now()-interval \'3 minutes\' AS worker_active FROM rca_schedule WHERE id=1').fetchone()
    runs=conn.execute('SELECT * FROM rca_runs ORDER BY id DESC LIMIT 30').fetchall()
    run=conn.execute('SELECT * FROM rca_runs WHERE id=%s',(run_id,)).fetchone() if run_id else (runs[0] if runs else None)
    findings=[]
    if run:
        findings=conn.execute("""SELECT f.id,f.run_id,f.department_code,f.facts,f.hypothesis,
            i.id AS inspection_id,i.status AS inspection_status,i.authority_level,i.officer AS inspection_officer,
            i.note AS inspection_note,i.scheduled_for
            FROM rca_findings f LEFT JOIN rca_finding_inspections link ON link.finding_id=f.id
            LEFT JOIN rca_inspections i ON i.id=link.inspection_id
            WHERE f.run_id=%s ORDER BY f.priority_score DESC,f.id""",(run['id'],)).fetchall()
    return {'schedule':schedule,'runs':runs,'run':run,'findings':findings,'interval_days':WINDOW_DAYS}


def update_inspection(conn, inspection_id, payload):
    clean_note=mask_pii(payload.note.strip())[0]
    row=conn.execute("""UPDATE rca_inspections SET status=%s,authority_level=%s,officer=%s,note=%s,scheduled_for=COALESCE(%s,scheduled_for),updated_at=now()
        WHERE id=%s RETURNING *""",(payload.status,payload.authority_level,payload.officer.strip(),clean_note,payload.scheduled_for,inspection_id)).fetchone()
    if not row:raise LookupError('Inspection not found')
    audit(conn,'officer:'+payload.officer.strip(),'rca_inspection_updated','rca_inspection',str(inspection_id),
          {'status':payload.status,'authority_level':payload.authority_level,'note':clean_note})
    # Inspection outcome never changes citizen grievance closure.
    return {k:v for k,v in row.items() if k!='location'}
