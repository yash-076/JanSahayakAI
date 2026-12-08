"""Transparent complaint cohorts, bounded spatial hotspots and impact scenarios."""
from collections import Counter, defaultdict
from datetime import timedelta
from itertools import product
import math

EARTH_M = 6371000
SEVERITY = {'low': 1, 'normal': 2, 'high': 3, 'critical': 4}


def distance_m(a, b):
    lat1, lat2 = math.radians(a['lat']), math.radians(b['lat'])
    dlat, dlng = lat2-lat1, math.radians(b['lng']-a['lng'])
    h = math.sin(dlat/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlng/2)**2
    return EARTH_M * 2 * math.asin(min(1, math.sqrt(h)))


def precise(row):
    return row.get('lat') is not None and row.get('lng') is not None and (row.get('location_resolution') or {}).get('precision', 'pin') in {'pin', 'landmark'}


def reports_by_department(rows):
    """One observation per citizen reference/desk; extra tasks do not inflate frequency."""
    grouped = {}
    for row in rows:
        key = (row['grievance_id'], row['department_code'] or 'REVIEW')
        if key not in grouped:
            grouped[key] = {**row, 'department_code': key[1], 'task_ids': [], 'issue_ids': set(),
                            'categories': set(), 'summaries': [], 'resolved': True, 'reopened': False}
        report = grouped[key]
        report['task_ids'].append(row['task_id'])
        report['issue_ids'].add(row.get('duplicate_of_task_id') or row['task_id'])
        report['categories'].add(row['category'])
        report['summaries'].append(row.get('summary') or row['category'])
        report['resolved'] &= row['status'] == 'closed'
        report['reopened'] |= row['status'] == 'reopened'
        if SEVERITY.get(row['urgency'], 2) > SEVERITY.get(report['urgency'], 2):
            report['urgency'] = row['urgency']
    return list(grouped.values())


def complaint_points(rows):
    grouped = {}
    for report in reports_by_department(rows):
        gid = report['grievance_id']
        point = grouped.setdefault(gid, {key: report.get(key) for key in (
            'grievance_id', 'public_id', 'lat', 'lng', 'location_text', 'district', 'location_resolution', 'created_at', 'channel')})
        point.setdefault('departments', []).append({'code': report['department_code'], 'resolved': report['resolved'],
            'categories': sorted(report['categories']), 'task_ids': report['task_ids']})
        point['resolved'] = all(d['resolved'] for d in point['departments'])
    return list(grouped.values())


def summary(rows, now, trend_days=45, trend_end=None):
    points = complaint_points(rows)
    overdue_keys = {(r['grievance_id'], r['department_code'] or 'REVIEW') for r in rows if r['sla_due_at'] and r['sla_due_at'] < now and r['status'] != 'closed'}
    by_dept = defaultdict(lambda: {'total': 0, 'resolved': 0, 'unresolved': 0, 'overdue': 0})
    for report in reports_by_department(rows):
        d = by_dept[report['department_code']]
        d['total'] += 1
        d['resolved' if report['resolved'] else 'unresolved'] += 1
        d['overdue'] += int((report['grievance_id'],report['department_code']) in overdue_keys)
    # Daily received/fully closed complaints, rather than independent task counts.
    from zoneinfo import ZoneInfo
    zone = ZoneInfo('Asia/Kolkata')
    closed_times = defaultdict(list)
    for row in rows:
        if row.get('resolved_at'):
            closed_times[row['grievance_id']].append(row['resolved_at'])
    arrivals = Counter(p['created_at'].astimezone(zone).date().isoformat() for p in points)
    closures = Counter(max(closed_times[p['grievance_id']]).astimezone(zone).date().isoformat()
                       for p in points if p['resolved'] and closed_times[p['grievance_id']])
    trend = []
    trend_ref = trend_end or now
    for offset in range(trend_days-1, -1, -1):
        day = (trend_ref.astimezone(zone)-timedelta(days=offset)).date().isoformat()
        trend.append({'date': day, 'received': arrivals[day], 'resolved': closures[day]})
    category_refs = defaultdict(set)
    for row in rows:
        category_refs[row['category']].add(row['grievance_id'])
    return {'total': len(points), 'resolved': sum(p['resolved'] for p in points),
            'unresolved': sum(not p['resolved'] for p in points),
            'mapped': sum(precise(p) for p in points),
            'departments': [{'department': k, **v} for k,v in sorted(by_dept.items())],
            'categories': [{'category': k, 'count': len(v)} for k,v in sorted(category_refs.items(), key=lambda kv: -len(kv[1]))],
            'trend': trend}


def impact(count, unresolved, critical, previous, independent):
    """A disclosed prioritization heuristic and unchanged-rate scenario, not causal prediction."""
    components = {'frequency': round(min(count/10, 1)*30, 1),
                  'unresolved_share': round(unresolved/max(count,1)*30, 1),
                  'critical_share': round(critical/max(count,1)*20, 1),
                  'previous_window_recurrence': 20 if previous >= 3 else 0}
    return {'priority_score': round(sum(components.values()), 1), 'score_components': components,
            'next_45_days_baseline_reports': count,
            'scenarios': [{'reduction_percent': rate, 'reports_potentially_avoided': round(count*rate/100,1)} for rate in (10,25,50)],
            'basis': 'Next 45 days repeat the observed 45-day reporting rate. Reduction percentages are assumptions, not measured intervention effects.',
            'limitations': 'Not a validated forecast, causal finding, count of affected people or monetary benefit. Duplicate reports are demand signals, not independent failures.',
            'independent_issue_count': independent}


def hotspots(current, previous, radius_m=500, minimum=3):
    """Disjoint department groups bounded by radius from an actual reported location.

    ECEF grid neighbours bound search cost without planar-distance errors. No
    chaining: every member must be within radius of the displayed anchor.
    """
    output=[]
    by_dept=defaultdict(list)
    for row in current:
        if precise(row) and row['department_code'] != 'REVIEW':
            by_dept[row['department_code']].append(row)
    def cell(p):
        lat,lng=math.radians(p['lat']),math.radians(p['lng'])
        return tuple(math.floor(v/radius_m) for v in (
            EARTH_M*math.cos(lat)*math.cos(lng),EARTH_M*math.cos(lat)*math.sin(lng),EARTH_M*math.sin(lat)))
    for department, points in sorted(by_dept.items()):
        grid=defaultdict(list)
        for i,p in enumerate(points):grid[cell(p)].append(i)
        neighborhoods=[]
        for i,p in enumerate(points):
            key=cell(p)
            near=[j for delta in product((-1,0,1),repeat=3) for j in grid.get(tuple(key[k]+delta[k] for k in range(3)), []) if distance_m(p,points[j]) <= radius_m]
            neighborhoods.append((i,near))
        used=set()
        for i,near in sorted(neighborhoods,key=lambda pair:(-len(pair[1]),points[pair[0]]['created_at'],points[pair[0]]['grievance_id'])):
            if i in used:continue
            members=[points[j] for j in near if j not in used]
            if len(members)<minimum:continue
            used.update(j for j in near if j not in used)
            anchor=points[i]
            old=[p for p in previous if p['department_code']==department and precise(p) and distance_m(anchor,p)<=radius_m]
            count=len(members)
            unresolved=sum(not p['resolved'] for p in members)
            critical=sum(p['urgency']=='critical' for p in members)
            ids=set().union(*(p['issue_ids'] for p in members))
            metrics=impact(count,unresolved,critical,len(old),len(ids))
            output.append({'department': department,'lat': anchor['lat'],'lng': anchor['lng'],'radius_m':radius_m,
                'location_label':anchor.get('location_text') or anchor.get('district') or 'Reported map location',
                'report_count':count,'resolved':count-unresolved,'unresolved':unresolved,'critical':critical,
                'previous_reports':len(old),'reopened':sum(p['reopened'] for p in members),
                'categories':dict(Counter(c for p in members for c in p['categories'])),
                'evidence_references':[p['public_id'] for p in members],
                'masked_summaries':[s for p in members for s in p['summaries']][:20],
                'impact':metrics,'priority_score':metrics['priority_score'],
                'inspection_required':bool(len(old)>=minimum or unresolved>=minimum or critical or any(p['reopened'] for p in members))})
    return sorted(output,key=lambda f:(-f['priority_score'],-f['report_count'],f['department']))
