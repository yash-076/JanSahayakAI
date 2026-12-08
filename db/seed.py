"""Idempotent CLI seeder for JanSahayak AI (Kanpur wards, 150 complaints, cluster, and repeat repairs)."""

import argparse
import os
import random
from datetime import datetime, timedelta, timezone
from typing import Any

from app.clusters.embed import EMBEDDING_DIM, register_fake_embedder
from app.core.config import settings
from app.core.db import get_conn
from app.core.llm import register_mock
from app.intake.schemas import Category, Extraction, Issue, Urgency
from app.routing.priority import recompute_priority
from app.routing.service import create_grievance

KANPUR_WARDS = [
    (
        "Swaroop Nagar Ward 1",
        "KNP-W1",
        "MULTIPOLYGON(((80.305 26.450, 80.330 26.450, 80.330 26.475, 80.305 26.475, 80.305 26.450)))",
        (26.462, 80.317),
    ),
    (
        "Kakadeo Ward 2",
        "KNP-W2",
        "MULTIPOLYGON(((80.280 26.440, 80.305 26.440, 80.305 26.465, 80.280 26.465, 80.280 26.440)))",
        (26.452, 80.292),
    ),
    (
        "GT Road Ward 3",
        "KNP-W3",
        "MULTIPOLYGON(((80.330 26.430, 80.360 26.430, 80.360 26.455, 80.330 26.455, 80.330 26.430)))",
        (26.442, 80.345),
    ),
]

_TEMPLATES = [
    ("pothole", "high", "hi", "सड़क पर बड़ा गड्ढा है, दोपहिया वाहन गिर रहे हैं"),
    ("road_damage", "normal", "en", "Road surface is broken and uneven near the market"),
    ("drain_blockage", "high", "hi", "नाली जाम है और गंदा पानी सड़क पर बह रहा है"),
    ("garbage", "normal", "hinglish", "Kachra 4 din se nahi utha, badboo aa rahi hai"),
    ("sewage", "critical", "hi", "सीवर ओवरफ्लो हो रहा है, घरों में पानी घुस रहा है"),
    ("streetlight", "high", "hinglish", "Streetlight 1 hafte se band hai, raat me andhera rehta hai"),
    ("power_fault", "critical", "en", "Exposed electric wire sparking near transformer pole"),
    ("water_leak", "high", "hi", "मुख्य पाइपलाइन से लगातार पानी बह रहा है"),
]


def _register_seed_mocks() -> None:
    """Register deterministic mock extraction and fake embeddings for offline seeding."""
    settings.llm_provider = "mock"
    settings.embeddings_mode = "fake"
    os.environ["EMBEDDINGS"] = "fake"

    def _mock_extract(prompt_val: Any) -> Extraction:
        txt = (prompt_val.to_string() if hasattr(prompt_val, "to_string") else str(prompt_val)).lower()

        if "[vague]" in txt:
            return Extraction(
                issues=[
                    Issue(
                        category=Category.other,
                        sub_type="unclear_complaint",
                        urgency=Urgency.normal,
                        summary="Vague citizen complaint needing review",
                        confidence=0.35,
                    )
                ],
                location_text=None,
                language="hinglish",
                overall_confidence=0.35,
            )

        if "[multi]" in txt:
            return Extraction(
                issues=[
                    Issue(
                        category=Category.pothole,
                        sub_type="deep_pothole",
                        urgency=Urgency.high,
                        summary="Deep pothole on main lane",
                        confidence=0.91,
                    ),
                    Issue(
                        category=Category.drain_blockage,
                        sub_type="blocked_drain",
                        urgency=Urgency.normal,
                        summary="Blocked roadside drain",
                        confidence=0.87,
                    ),
                    Issue(
                        category=Category.streetlight,
                        sub_type="lamp_outage",
                        urgency=Urgency.high,
                        summary="Streetlight not working",
                        confidence=0.89,
                    ),
                ],
                location_text="Kanpur Ward",
                language="hi",
                overall_confidence=0.89,
            )

        if "water supply" in txt or "पानी नहीं" in txt:
            return Extraction(
                issues=[
                    Issue(
                        category=Category.water_supply,
                        sub_type="no_water_supply",
                        urgency=Urgency.high,
                        summary="No municipal water supply in Kakadeo block",
                        confidence=0.93,
                    )
                ],
                location_text="Kakadeo Ward 2, Kanpur",
                language="hi",
                overall_confidence=0.93,
            )

        if "gt-rd-07" in txt or "गड्ढा" in txt or "pothole" in txt:
            return Extraction(
                issues=[
                    Issue(
                        category=Category.pothole,
                        sub_type="recurring_pothole",
                        urgency=Urgency.high,
                        summary="Pothole reopened on GT Road segment",
                        confidence=0.92,
                    )
                ],
                location_text="GT Road Ward 3, Kanpur",
                language="hi",
                overall_confidence=0.92,
            )

        for cat, urg, lang, phrase in _TEMPLATES:
            if cat in txt or phrase[:12].lower() in txt:
                return Extraction(
                    issues=[
                        Issue(
                            category=Category(cat),
                            sub_type=cat,
                            urgency=Urgency(urg),
                            summary=phrase[:80],
                            confidence=0.88,
                        )
                    ],
                    location_text="Kanpur",
                    language=lang,  # type: ignore[arg-type]
                    overall_confidence=0.88,
                )

        return Extraction(
            issues=[
                Issue(
                    category=Category.road_damage,
                    sub_type="surface_damage",
                    urgency=Urgency.normal,
                    summary="Road surface damaged",
                    confidence=0.85,
                )
            ],
            location_text="Kanpur",
            language="en",
            overall_confidence=0.85,
        )

    register_mock(Extraction, _mock_extract)

    def _fake_embed(text: str) -> list[float]:
        vec = [0.0] * EMBEDDING_DIM
        if text.startswith("water_supply: No municipal water supply"):
            vec[0] = 1.0
            return vec
        # Keep non-cluster items orthogonal so only the 15 Kakadeo water complaints cluster.
        idx = abs(hash(text)) % (EMBEDDING_DIM - 2) + 2
        vec[idx] = 1.0
        return vec

    register_fake_embedder(_fake_embed)


def _backdate(conn: Any, public_id: str, task_ids: list[int], created_at: datetime) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE grievances SET created_at = %s, updated_at = %s WHERE public_id = %s",
            (created_at, created_at, public_id),
        )
        cur.execute(
            "UPDATE tasks SET created_at = %s WHERE id = ANY(%s)",
            (created_at, task_ids),
        )
    for tid in task_ids:
        recompute_priority(conn, tid)


def seed_all(use_mock: bool = False) -> dict[str, int]:
    """Seed 3 Kanpur wards, 150 complaints, 15-task water cluster, and 3-repair road."""
    if use_mock:
        _register_seed_mocks()

    now = datetime.now(timezone.utc)
    rng = random.Random(42)
    created_grievances = 0

    with get_conn() as conn:
        with conn.cursor() as cur:
            for name, code, wkt, _center in KANPUR_WARDS:
                cur.execute(
                    """
                    INSERT INTO wards (name, code, geom)
                    VALUES (%s, %s, ST_GeomFromText(%s, 4326))
                    ON CONFLICT (code) DO NOTHING
                    """,
                    (name, code, wkt),
                )

            cur.execute("SELECT COUNT(*) AS cnt FROM grievances")
            existing_count = int(cur.fetchone()["cnt"])
            if existing_count >= 150:
                print(f"Database already has {existing_count} grievances; skipping seed.")
                return {"wards": 3, "grievances_created": 0}

            # Seed 3 repairs for Road-GT-Rd-07 in Ward 3 (6-8 weeks apart in past 6 months)
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM repairs WHERE asset_ref = 'Road-GT-Rd-07'"
            )
            repair_times = [
                now - timedelta(days=160),
                now - timedelta(days=110),
                now - timedelta(days=55),
            ]
            if int(cur.fetchone()["cnt"]) == 0:
                for idx, r_time in enumerate(repair_times, start=1):
                    cur.execute(
                        """
                        INSERT INTO repairs (
                            department_code, asset_ref, category, location,
                            repaired_at, status, notes, completed_at
                        )
                        VALUES (
                            'PWD', 'Road-GT-Rd-07', 'pothole',
                            ST_SetSRID(ST_MakePoint(80.345, 26.442), 4326)::geography,
                            %s, 'completed', %s, %s
                        )
                        """,
                        (r_time, f"Patch repair #{idx} on GT Road", r_time),
                    )

        # 1) 15 water-supply complaints within ~300m in Ward 2 (Kakadeo)
        for i in range(15):
            res = create_grievance(
                conn,
                raw_text=f"काकादेव ब्लॉक {i + 1} में सुबह से पानी नहीं आ रहा है, water supply band hai.",
                lat=26.452 + (i * 0.00012),
                lng=80.292 + (i * 0.00008),
                location_text=f"Kakadeo Block {i + 1}, Kanpur",
            )
            _backdate(conn, res["public_id"], [t["id"] for t in res["tasks"]], now - timedelta(days=2))
            created_grievances += 1

        # 2) 9 pothole complaints near Road-GT-Rd-07 (3 after each of the 3 repairs)
        for r_idx, r_time in enumerate(repair_times):
            for j in range(3):
                res = create_grievance(
                    conn,
                    raw_text=f"GT-Rd-07 पर मरम्मत के बाद फिर बड़ा गड्ढा हो गया है (रिपोर्ट {r_idx + 1}.{j + 1})।",
                    lat=26.442 + (j * 0.0002),
                    lng=80.345 + (j * 0.0002),
                    location_text="GT Road Segment 07, Kanpur",
                )
                _backdate(
                    conn,
                    res["public_id"],
                    [t["id"] for t in res["tasks"]],
                    r_time + timedelta(days=7 + j * 4),
                )
                created_grievances += 1

        # 3) 10 deliberately vague complaints (land in review queue)
        for i in range(10):
            res = create_grievance(
                conn,
                raw_text=f"[vague] यहाँ बहुत समस्या है कृपया देखें #{i + 1}",
                lat=26.452,
                lng=80.292,
                location_text=None,
            )
            _backdate(conn, res["public_id"], [t["id"] for t in res["tasks"]], now - timedelta(days=1))
            created_grievances += 1

        # 4) 116 mixed complaints (including multi-issue and fake PII) -> total = 150
        for i in range(116):
            ward_idx = i % 3
            _, _, _, (clat, clng) = KANPUR_WARDS[ward_idx]
            lat = clat + rng.uniform(-0.008, 0.008)
            lng = clng + rng.uniform(-0.008, 0.008)
            days_old = rng.randint(1, 20)

            if i % 15 == 0:
                text = (
                    f"[multi] मेरा नाम राजेश वर्मा है, फोन 9876543210, आधार 1234 5678 9012। "
                    f"वार्ड {ward_idx + 1} में गड्ढा है, नाली जाम है और स्ट्रीट लाइट खराब है।"
                )
            else:
                cat, _urg, _lang, phrase = _TEMPLATES[i % len(_TEMPLATES)]
                pii = f" संपर्क 98112233{i % 100:02d}" if i % 12 == 0 else ""
                text = f"[{cat}] {phrase}.{pii}"

            res = create_grievance(conn, raw_text=text, lat=lat, lng=lng)
            _backdate(
                conn,
                res["public_id"],
                [t["id"] for t in res["tasks"]],
                now - timedelta(days=days_old),
            )
            created_grievances += 1
            if created_grievances % 25 == 0:
                print(f"Seeded {created_grievances}/150 grievances...")

    print(f"Done! Seeded {created_grievances} grievances across 3 Kanpur wards.")
    return {"wards": 3, "grievances_created": created_grievances}


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed JanSahayak AI database.")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use mock LLM and fake embeddings (no API key required).",
    )
    args = parser.parse_args()
    seed_all(use_mock=args.mock)


if __name__ == "__main__":
    main()
