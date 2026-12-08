"""Grounded routing decisions for responsibilities shared across departments."""
from app.intake.schemas import Extraction, Issue, SupportingAction
from app.routing.coordination import build_support_plan, next_suffix

MAPPING = {"water_leak": "WATER", "road_damage": "PWD", "pothole": "PWD", "garbage": "MC"}
TEXT = "The water main is leaking and has washed away the road, leaving a deep pothole."


def extraction(actions, extra=None):
    issue = Issue(category="water_leak", sub_type="water_main", urgency="high", summary=TEXT,
                  confidence=.95, routing_reason="WATER must repair the leaking main.", supporting_actions=actions)
    return Extraction(issues=[issue, *(extra or [])], language="en", overall_confidence=.95)


def support(category="road_damage", evidence="washed away the road", confidence=.95):
    return SupportingAction(category=category, summary="Restore the damaged road", reason="Road repair is needed after the water main is fixed.", evidence=evidence, confidence=confidence)


def test_joint_responsibility_is_evidence_grounded_and_mapped():
    plan = build_support_plan(extraction([support()]), TEXT, MAPPING.get)
    assert [(a["issue_index"], a["department"], a["category"]) for a in plan["actions"]] == [(0, "PWD", "road_damage")]
    assert not plan["review_indexes"]
    assert "PWD" in plan["reasons"][0]


def test_uncertain_unsupported_or_unmapped_actions_need_officer_review():
    for action in [support(confidence=.1), support(evidence="collapsed electricity pole"), support(evidence=""), support(category="other")]:
        plan = build_support_plan(extraction([action]), TEXT, MAPPING.get)
        assert not plan["actions"]
        assert plan["review_indexes"] == {0}
        assert "Officer review required" in plan["reasons"][0]


def test_repeated_department_actions_merge_and_existing_primary_is_not_duplicated():
    plan = build_support_plan(extraction([support(), support(category="pothole", evidence="deep pothole")]), TEXT, MAPPING.get)
    assert len(plan["actions"]) == 1
    extra = Issue(category="road_damage", sub_type="road", urgency="normal", summary="Restore the road", confidence=.9)
    plan = build_support_plan(extraction([support()], [extra]), TEXT, MAPPING.get)
    assert not plan["actions"]
    assert "PWD" in plan["reasons"][0]


def test_low_confidence_primary_blocks_automatic_support():
    item = extraction([support()])
    item.issues[0].confidence = .2
    assert build_support_plan(item, TEXT, MAPPING.get)["review_indexes"] == {0}


def test_suffix_allocation_handles_gaps_and_more_than_26_tasks():
    assert next_suffix({"A", "C"}) == "B"
    assert next_suffix({chr(65 + n) for n in range(26)} | {"T27"}) == "T28"


def test_flood_damaged_pole_routes_electricity_and_grounded_water_support():
    text = 'Electricity pole has fallen due to flood and has been lying there since the day before yesterday'
    output = Extraction(issues=[Issue(category='power_fault', sub_type='fallen_pole', urgency='high', summary='Unrepaired fallen electricity pole', confidence=.95,
        supporting_actions=[SupportingAction(category='flooding', summary='Assess flood impact and coordinate safe site access', reason='The unresolved pole collapse is explicitly flood-related; current water conditions need assessment.', evidence='due to flood', confidence=.9)])], language='en', overall_confidence=.95)
    mapping={'power_fault':'ELEC','flooding':'WATER'}
    plan=build_support_plan(output,text,mapping.get)
    assert len(plan['actions'])==1 and plan['actions'][0]['department']=='WATER'
    assert plan['actions'][0]['category']=='flooding'
    assert not plan['review_indexes']
    assert {mapping[issue.category.value] for issue in output.issues} | {action['department'] for action in plan['actions']} == {'ELEC','WATER'}


def test_missing_flood_mapping_goes_to_review_instead_of_inventing_a_desk():
    text='Flooding has damaged an electricity pole'
    output=Extraction(issues=[Issue(category='power_fault',sub_type='fallen_pole',urgency='high',summary=text,confidence=.95,
        supporting_actions=[SupportingAction(category='flooding',summary='Assess flood impact',reason='Flood-damaged site',evidence='Flooding',confidence=.9)])],language='en',overall_confidence=.95)
    plan=build_support_plan(output,text,{'power_fault':'ELEC'}.get)
    assert plan['review_indexes']=={0} and not plan['actions']
