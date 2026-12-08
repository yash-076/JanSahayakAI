"""Bounded local measurements, with zero real AI, speech, map or Twilio calls.

Run: .venv/bin/python scripts/scalability_benchmark.py
Optional, low-volume read-only DB snapshot (never a database load test):
  .venv/bin/python scripts/scalability_benchmark.py --snapshot-only

API timings use the existing in-memory SQL test double. They measure application
overhead, NOT production capacity, durable storage, network or provider latency.
"""
import argparse
import asyncio
import csv
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import io
import json
import math
import os
from pathlib import Path
import platform
import random
import resource
import socket
import statistics
import sys
from threading import Lock
import time
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def stats(values):
    ordered = sorted(values)
    if not ordered:
        return None
    return {"samples": len(values), "p50_ms": round(statistics.median(values), 3),
            "p95_ms": round(ordered[math.ceil(.95 * len(values)) - 1], 3),
            "max_ms": round(max(values), 3)}


def timed(fn):
    start = time.perf_counter()
    result = fn()
    return result, (time.perf_counter() - start) * 1000


def rows_for(n, dense=False):
    now = datetime.now(timezone.utc)
    return [{"task_id": i+1, "grievance_id": i+1, "public_id": f"BENCH-{i+1}",
             "department_code": "WATER", "category": "water_supply", "urgency": "normal",
             "status": "open", "duplicate_of_task_id": None, "summary": "Synthetic water outage",
             "created_at": now - timedelta(days=i % 45), "sla_due_at": now - timedelta(hours=1),
             "resolved_at": None, "location_resolution": {"precision": "pin"},
             "location_text": "Synthetic site", "district": "Synthetic", "channel": "web",
             "lat": 26.45 + (i % 100) * (0.000001 if dense else .02),
             "lng": 80.3 + (i // 100) * (0.000001 if dense else .02)} for i in range(n)]


def analytics_bench():
    from app.oversight.analytics import summary, reports_by_department, hotspots
    result = []
    for dense, sizes in [(False, [100, 1000, 10000]), (True, [100, 500, 1000])]:
        for n in sizes:
            rows = rows_for(n, dense)
            summary_times, spatial_times = [], []
            peak_bytes = 0
            for _ in range(3):
                overview, ms = timed(lambda: summary(rows, datetime.now(timezone.utc)))
                assert overview["total"] == n
                summary_times.append(ms)
                grouped = reports_by_department(rows)
                findings, ms = timed(lambda: hotspots(grouped, [], minimum=3))
                spatial_times.append(ms)
                peak_bytes = max(peak_bytes, len(json.dumps(findings, default=str).encode()))
            result.append({"rows": n, "layout": "dense_same_500m_area" if dense else "dispersed_2km_grid",
                           "summary": stats(summary_times), "hotspots": stats(spatial_times),
                           "findings": len(findings), "findings_json_bytes": peak_bytes})
            print(f"analytics {n} {'dense' if dense else 'dispersed'}: hotspots p95={max(spatial_times):.1f} ms", flush=True)
    return result


async def api_bench():
    import httpx
    from PIL import Image
    from app.main import app
    from app.core.llm import register_mock
    from app.intake.schemas import FollowUp, Extraction, Issue
    from app.intake.photo import PhotoDraft
    from app.intake.stt import register_mock_stt
    from app.intake import router
    from app.channels import router as channels, provider
    from tests.test_intake_sessions import _FakeSessionDB

    counts, prompt_chars = Counter(), Counter()
    lock = Lock()
    def mock(schema, value):
        def invoke(prompt):
            with lock:
                counts[schema.__name__] += 1
                # Text prompts only; NOT a token measurement or image token estimate.
                if schema is not PhotoDraft:
                    prompt_chars[schema.__name__] += len(str(prompt))
            return value
        register_mock(schema, invoke)
    mock(FollowUp, FollowUp(complete=True, language="en"))
    mock(Extraction, Extraction(issues=[Issue(category="pothole", sub_type="road",
        urgency="high", summary="Synthetic pothole near Govind Nagar", confidence=.95)],
        location_text="Govind Nagar, Kanpur", language="en", overall_confidence=.95))
    mock(PhotoDraft, PhotoDraft(observations=["Road damage"], complaint_draft="Synthetic pothole",
        uncertainty="Mock response; no visual inference", confidence=.95))
    register_mock_stt(lambda *args: {"text": "Synthetic pothole near Govind Nagar, Kanpur for two days",
                                   "language": "en", "confidence": .95})

    @contextmanager
    def fake_connection():
        with _FakeSessionDB().connect() as conn:
            yield conn
    wav = io.BytesIO()
    with wave.open(wav, "wb") as file:
        file.setnchannels(1); file.setsampwidth(2); file.setframerate(16000)
        file.writeframes(b"\0\0" * 16000 * 20)
    audio = wav.getvalue()
    image = Image.frombytes("RGB", (1600, 1200), random.Random(42).randbytes(1600 * 1200 * 3))
    jpeg = io.BytesIO(); image.save(jpeg, "JPEG", quality=85)
    photo = jpeg.getvalue()
    payload = {"text": "Synthetic pothole near Govind Nagar, Kanpur for two days",
               "lat": 26.45, "lng": 80.3}
    from app.core.config import settings
    settings.twilio_enabled = True
    settings.twilio_account_sid = "AC" + "0" * 32
    settings.twilio_auth_token = "benchmark-only-not-a-real-secret"
    settings.twilio_public_base_url = "https://benchmark.invalid"
    settings.twilio_phone_number = "+15555550100"
    fields = {"AccountSid": settings.twilio_account_sid, "CallSid": "CA" + "1" * 32,
              "From": "+15555550101", "To": settings.twilio_phone_number, "Direction": "inbound"}
    signature = provider.signature(settings.twilio_public_base_url + "/webhooks/twilio/voice", fields)
    results = []
    with patch.object(router, "get_conn", fake_connection), patch.object(channels, "get_conn", fake_connection), patch.object(
        channels, "conversation", return_value={"version": 0, "state": {"stage": "consent"}}):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://in-process") as client:
            async def run_case(kind):
                if kind == "voice_preview_then_ticket":
                    response = await client.post('/speech/transcribe', files={"audio": ("demo.wav", audio, "audio/wav")},
                                                 data={"language_hint": "en", "dialect": "en"})
                    response.raise_for_status()
                    assert response.json()["text"]
                elif kind == "photo_preview_then_ticket":
                    response = await client.post('/intake/photo/analyze', files={"image": ("demo.jpg", photo, "image/jpeg")},
                                                 data={"caption": "Synthetic road issue", "language": "en"})
                    response.raise_for_status()
                    assert response.json()["requires_confirmation"]
                elif kind == "signed_voice_webhook":
                    response = await client.post('/webhooks/twilio/voice', data=fields, headers={"X-Twilio-Signature": signature})
                    response.raise_for_status()
                    assert '<Response>' in response.text and '<Gather' in response.text
                    return
                response = await client.post('/intake/start', json=payload)
                response.raise_for_status()
                data = response.json()
                assert data["done"] and data["tasks"][0]["department"] == "PWD"

            for kind in ["text_ticket", "voice_preview_then_ticket", "photo_preview_then_ticket", "signed_voice_webhook"]:
                await run_case(kind)  # Warm imports, PII initialization and framework caches.
                for concurrency in (1, 4, 16):
                    n = max(100, concurrency * 20)
                    sem = asyncio.Semaphore(concurrency)
                    latencies, errors = [], Counter()
                    before = counts.copy()
                    async def one():
                        async with sem:
                            start = time.perf_counter()
                            try:
                                await run_case(kind)
                            except Exception as exc:
                                errors[type(exc).__name__] += 1
                            finally:
                                latencies.append((time.perf_counter()-start)*1000)
                    start = time.perf_counter()
                    await asyncio.gather(*(one() for _ in range(n)))
                    elapsed = time.perf_counter()-start
                    result = {"workload": kind, "concurrency": concurrency, "operations": n,
                        "elapsed_seconds": round(elapsed, 4), "operations_per_second": round(n/elapsed, 2),
                        "latency": stats(latencies), "errors": dict(errors),
                        "successful_operations": n-sum(errors.values()), "mock_structured_calls": dict(counts-before)}
                    results.append(result)
                    print(f"{kind} c={concurrency}: {n/elapsed:.1f} ops/s; p95={result['latency']['p95_ms']} ms; errors={sum(errors.values())}", flush=True)
    return {"method": "In-process ASGI, warm, closed-loop concurrency; fresh fake SQL store per ticket request; no durable writes. Voice/photo timings include preview + submission but exclude human confirmation delay. Voice webhook uses a fake conversation store and does not place calls.",
            "results": results, "mock_structured_calls_including_warmups": dict(counts),
            "text_prompt_characters_including_warmups": dict(prompt_chars),
            "synthetic_media": {"audio_duration_seconds": 20, "pcm_wav_bytes": len(audio),
                                "photo_dimensions": [1600, 1200], "jpeg_bytes": len(photo)}}


def snapshot(database_url):
    """A few bounded SELECTs, no writes/locks, no complaint text or peer data exported."""
    import psycopg
    from psycopg.rows import dict_row
    if not database_url:
        return {"status": "unavailable", "reason": "No database configured"}
    connection_times = []
    conn = None
    try:
        for _ in range(3):
            conn, elapsed = timed(lambda: psycopg.connect(database_url, connect_timeout=5,
                row_factory=dict_row, options="-c default_transaction_read_only=on -c statement_timeout=2000 -c lock_timeout=500"))
            connection_times.append(elapsed)
            conn.close()
        with psycopg.connect(database_url, connect_timeout=5, row_factory=dict_row,
            options="-c default_transaction_read_only=on -c statement_timeout=2000 -c lock_timeout=500") as conn:
            inventory = conn.execute("""SELECT
                (SELECT count(*) FROM grievances) AS complaints,
                (SELECT count(*) FROM tasks) AS tasks,
                (SELECT count(*) FROM tasks WHERE status='closed') AS closed_tasks,
                (SELECT count(*) FROM tasks WHERE status!='closed' AND sla_due_at<now()) AS overdue_tasks,
                (SELECT count(*) FROM channel_events WHERE status='queued') AS queued_channel_events,
                (SELECT EXTRACT(EPOCH FROM now()-min(created_at)) FROM channel_events WHERE status='queued') AS oldest_queued_age_seconds,
                (SELECT count(*) FROM channel_outbox WHERE status='pending') AS pending_outbox,
                (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()) AS database_connections,
                current_setting('max_connections')::int AS server_max_connections""").fetchone()
            sizes = conn.execute("""SELECT relname AS table_name, pg_total_relation_size(relid) AS total_bytes,
                pg_relation_size(relid) AS heap_bytes, n_live_tup AS estimated_live_rows
                FROM pg_stat_user_tables WHERE schemaname='public'
                AND relname IN ('grievances','tasks','audit_log','channel_events','channel_audio') ORDER BY relname""").fetchall()
            latencies = []
            for _ in range(10):
                # Bounded queue-page query, IDs/status only, fetched and discarded.
                _, elapsed = timed(lambda: conn.execute("""SELECT id, status, priority_score FROM tasks
                    ORDER BY priority_score DESC LIMIT 100""").fetchall())
                latencies.append(elapsed)
            departments = conn.execute("""SELECT department_code, count(*) AS total,
                count(*) FILTER (WHERE status!='closed') AS backlog,
                count(*) FILTER (WHERE created_at>=now()-interval '24 hours') AS arrivals_24h,
                count(*) FILTER (WHERE resolved_at>=now()-interval '24 hours' AND status='closed') AS closures_24h
                FROM tasks GROUP BY department_code""").fetchall()
            plan = conn.execute("""EXPLAIN (ANALYZE, FORMAT JSON) SELECT id, status, priority_score
                FROM tasks ORDER BY priority_score DESC LIMIT 100""").fetchone()['QUERY PLAN'][0]
            return {"status": "measured_read_only", "connection_setup": stats(connection_times),
                "queue_page_query_roundtrip": stats(latencies), "inventory": inventory,
                "table_sizes": sizes, "departments": departments,
                "queue_page_server_execution_ms": plan['Execution Time'],
                "limitations": "Current small dataset, 10 sequential warm query samples, client-to-remote-DB roundtrip. Not a sustained load test, production API latency or maximum capacity. max_connections is server-wide, not guaranteed application quota."}
    except Exception as exc:
        return {"status": "unavailable", "error_type": type(exc).__name__,
                "reason": "Connection/query unavailable; no provider calls or database writes attempted."}
    finally:
        if conn is not None:
            conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot-only', action='store_true')
    parser.add_argument('--output', default='artifacts/scalability-report.json')
    args = parser.parse_args()
    from dotenv import dotenv_values
    database_url = os.environ.get('DATABASE_URL') or dotenv_values(ROOT / '.env').get('DATABASE_URL', '')
    # Override before importing app config; dotenv never overrides existing env.
    for name in ['GOOGLE_API_KEY', 'OPENAI_API_KEY', 'GROQ_API_KEY', 'SARVAM_API_KEY',
                 'TWILIO_AUTH_TOKEN', 'TWILIO_ACCOUNT_SID', 'DATABASE_URL']:
        os.environ[name] = ''
    os.environ.update(LLM_PROVIDER='mock', STT_PROVIDER='mock', EMBEDDINGS='fake', TWILIO_ENABLED='false')
    output = ROOT / args.output
    if args.snapshot_only:
        report = json.loads(output.read_text()) if output.exists() else {}
        report['database_snapshot'] = snapshot(database_url)
        print('Database snapshot: ' + report['database_snapshot']['status'])
    else:
        # Fail rather than accidentally spending API quota or placing calls.
        def no_network(*args, **kwargs):
            raise RuntimeError('External network disabled by scalability benchmark')
        start = time.perf_counter()
        with patch.object(socket.socket, 'connect', no_network), patch.object(socket.socket, 'connect_ex', no_network):
            report = {"generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "environment": {"python": platform.python_version(), "platform": platform.platform(), "cpu_count": os.cpu_count()},
                "external_llm_requests": 0, "external_speech_requests": 0, "external_twilio_calls": 0,
                "api_overhead": asyncio.run(api_bench()), "analytics": analytics_bench()}
        report['duration_seconds'] = round(time.perf_counter()-start, 2)
        from app.intake import masking
        report['environment']['pii_masking'] = 'presidio_and_regex' if masking._ANALYZER is not None else 'regex_fallback_no_spacy_model'
        report['sampling_limits'] = 'Short warm runs, 100–320 operations per concurrency/workload; analytics 3 samples per case (p95 is therefore the maximum); no sustained soak, real DB writes, real providers or actual phone calls.'
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        report['process_peak_rss_mib'] = round(rss / (1024**2 if sys.platform == 'darwin' else 1024), 2)
        media = report['api_overhead']['synthetic_media']
        report['planning_scenarios'] = [{"complaints_per_day": n,
            "assumptions": "20% arrive in busiest hour; 20-second calls; all complaints take the same named path; excludes follow-up retries and RCA",
            "peak_complaints_per_second": round(n*.2/3600, 4),
            "concurrent_calls_if_all_voice": round(n*.2/3600*20, 3),
            "peak_structured_requests_per_minute_text_with_pin": round(n*.2/60*2, 2),
            "peak_structured_requests_per_minute_text_with_location_lookup": round(n*.2/60*4, 2),
            "monthly_pcm_wav_gib_if_all_voice_retained": round(n*30*media['pcm_wav_bytes']/1024**3, 3),
            "monthly_jpeg_gib_if_all_photos_retained": round(n*30*media['jpeg_bytes']/1024**3, 3),
        } for n in (100, 1000, 10000)]
        report['not_measured'] = ['Production sustained throughput and HTTP network latency',
            'Real model/STT/TTS latency, token usage, quotas and cost', 'Actual concurrent Twilio calls',
            'Real database writes/worker throughput/spatial queries at scale and duplicate correctness under contention',
            'Operational officer resolution rate; current snapshot is descriptive only']
        report['code_constraints'] = {
            'db_connection_pool': False, 'channel_workers_per_process': 1,
            'worker_wait_after_processed_event_seconds': .2,
            'worker_event_upper_bound_per_minute_without_processing_or_delivery_time': 300,
            'geocoder_min_interval_seconds_per_process': 1.05,
            'geocoder_uncached_request_upper_bound_per_minute_without_network_time': round(60/1.05, 2),
            'workflow_lock': 'one shared transaction advisory lock serializes duplicate/resolution workflow',
            'hotspot_dense_neighborhoods': 'quadratic pair enumeration and stored neighbor lists in dense areas',
        }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, default=str) + '\n')
    if 'api_overhead' in report:
        with output.with_suffix('.csv').open('w', newline='') as file:
            writer = csv.writer(file)
            writer.writerow(['workload', 'concurrency', 'operations', 'operations_per_second', 'p50_ms', 'p95_ms', 'errors'])
            for result in report['api_overhead']['results']:
                writer.writerow([result['workload'], result['concurrency'], result['operations'], result['operations_per_second'],
                                 result['latency']['p50_ms'], result['latency']['p95_ms'], sum(result['errors'].values())])
    print('Saved ' + str(output.relative_to(ROOT)), flush=True)


if __name__ == '__main__':
    main()
