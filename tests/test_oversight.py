"""Complaint-level aggregation, bounded geospatial RCA and transparent scenarios."""
from datetime import datetime,timedelta,timezone
import pytest
from app.oversight.analytics import complaint_points,reports_by_department,hotspots,summary,impact,distance_m
from app.oversight.router import InspectionUpdate
from app.oversight.service import fallback_hypothesis

NOW=datetime(2026,12,8,tzinfo=timezone.utc)


def row(gid,department='WATER',lat=26.5,lng=80.3,status='open',**extra):
    return {'task_id':gid*10,'grievance_id':gid,'public_id':f'JS-QA{gid}', 'category':'water_supply',
            'department_code':department,'status':status,'urgency':'normal','duplicate_of_task_id':None,
            'summary':'Synthetic water supply outage','sla_due_at':NOW-timedelta(days=1),'resolved_at':None,
            'created_at':NOW-timedelta(days=2),'lat':lat,'lng':lng,'location_resolution':{'precision':'pin'},
            'location_text':'Synthetic test location','district':'Test district','channel':'demo',**extra}


def test_map_uses_complaint_closure_not_just_one_department():
    rows=[row(1,status='closed'),row(1,'ELEC',task_id=11,category='power_fault'),row(2,status='closed')]
    points=complaint_points(rows)
    assert len(points)==2
    assert not points[0]['resolved'] and len(points[0]['departments'])==2
    assert points[1]['resolved']
    agg=summary(rows,NOW)
    assert (agg['total'],agg['resolved'],agg['unresolved'])==(2,1,1)
    assert sum(d['total'] for d in agg['departments'])==3


def test_duplicate_reports_increase_frequency_but_not_independent_failures():
    rows=[row(1),row(1,task_id=11),row(2,duplicate_of_task_id=10),row(3,duplicate_of_task_id=10)]
    reports=reports_by_department(rows)
    assert len(reports)==3
    findings=hotspots(reports,[],500,3)
    assert findings[0]['report_count']==3
    assert findings[0]['impact']['independent_issue_count']==2 # task11 remains separate work
    assert findings[0]['inspection_required']


def test_radius_does_not_chain_distant_neighbours_into_one_cluster():
    rows=[row(i+1,lat=26.5+i*.001) for i in range(9)]
    reports=reports_by_department(rows)
    findings=hotspots(reports,[],250,3)
    assert findings
    for f in findings:
        members=[r for r in reports if r['public_id'] in f['evidence_references']]
        assert all(distance_m(f,r)<=250 for r in members)
    references=[ref for f in findings for ref in f['evidence_references']]
    assert len(references)==len(set(references))


def test_departments_separate_coarse_pins_excluded_and_prior_window_compared():
    current=[row(i) for i in range(1,4)]+[row(i,'ELEC') for i in range(4,7)]
    current.append(row(7,location_resolution={'precision':'area'}))
    previous=[row(i) for i in range(10,13)]
    findings=hotspots(reports_by_department(current),reports_by_department(previous),500,3)
    assert {f['department'] for f in findings}=={'WATER','ELEC'}
    water=next(f for f in findings if f['department']=='WATER')
    elec=next(f for f in findings if f['department']=='ELEC')
    assert water['report_count']==3 and water['previous_reports']==3
    assert elec['previous_reports']==0
    assert 'JS-QA7' not in water['evidence_references']
    assert water['impact']['score_components']['previous_window_recurrence']==20


def test_closed_recurring_area_still_gets_inspection_not_ignored():
    reports=reports_by_department([row(i,status='closed') for i in range(1,4)])
    old=reports_by_department([row(i) for i in range(10,13)])
    finding=hotspots(reports,old)[0]
    assert finding['unresolved']==0 and finding['inspection_required']


def test_small_missing_or_unassigned_groups_do_not_invent_hotspots():
    reports=reports_by_department([row(1),row(2),row(3,lat=None),row(4,department=None)])
    assert not hotspots(reports,[])
    assert summary([row(1,lat=None)],NOW)['mapped']==0


def test_future_benefit_is_a_disclosed_scenario_not_a_causal_claim():
    result=impact(20,10,1,5,12)
    assert result['next_45_days_baseline_reports']==20
    assert result['scenarios'][1]=={'reduction_percent':25,'reports_potentially_avoided':5.0}
    assert 0<=result['priority_score']<=100
    assert 'assumptions' in result['basis'] and 'Not a validated forecast' in result['limitations']
    assert fallback_hypothesis('Unavailable')['source']=='rules_based_fallback'
    assert fallback_hypothesis('Unavailable')['confidence'] is None


def test_inspection_needs_named_actor_note_and_timezone():
    with pytest.raises(ValueError):InspectionUpdate(status='scheduled',officer='admin',note='Inspect')
    with pytest.raises(ValueError):InspectionUpdate(status='scheduled',officer='admin',note='Inspect',scheduled_for='2026-12-09T10:00')
    with pytest.raises(ValueError):InspectionUpdate(status='completed',officer=' ',note=' ')
    assert InspectionUpdate(status='scheduled',officer='admin',note='Inspect',scheduled_for='2026-12-09T10:00+05:30').authority_level==2


def test_historical_window_trend_is_anchored_to_the_reviewed_period():
    old_end=NOW-timedelta(days=90)
    report=row(1,created_at=old_end-timedelta(days=1))
    result=summary([report],NOW,trend_days=46,trend_end=old_end)
    assert sum(day['received'] for day in result['trend'])==1
    assert result['trend'][-1]['date']==old_end.astimezone(__import__('zoneinfo').ZoneInfo('Asia/Kolkata')).date().isoformat()
