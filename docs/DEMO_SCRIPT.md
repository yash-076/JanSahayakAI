# JanSahayak AI — 5-Minute Live Demo Script

## Pre-flight
1. Ensure `.env` has `DATABASE_URL` (Supabase Session Pooler) and `LLM_PROVIDER=gemini` (with `GOOGLE_API_KEY`) or `LLM_PROVIDER=mock`.
2. Seed the Kanpur dataset (150 complaints, 3 wards, 15-task water cluster, 3-repair `Road-GT-Rd-07`):
   ```powershell
   .\.venv\Scripts\python.exe -m db.seed --mock
   ```
3. Generate the 4 EXIF demo photos (`tests/assets/photos/*.jpg`):
   ```powershell
   .\.venv\Scripts\python.exe -m tests.assets.make_photos
   ```
4. Start the API server and open Swagger UI at `http://127.0.0.1:8000/docs`:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
   ```

---

## Step 1 (0:00–1:00) — Conversational Hindi Intake + PII Masking + Task Split
- **Endpoint**: `POST /intake/start`
  - Body: `{"text": "सड़क पर गड्ढा है और स्ट्रीट लाइट बंद है, 2 दिन से दिक्कत है"}`
  - **Expected**: `done: false`, 1 polite Hindi follow-up question asking for location (`missing_fields: ["location"]`).
- **Endpoint**: `POST /intake/{session_id}/reply`
  - Body: `{"text": "काकादेव मेन रोड के पास, मेरा फोन 9876543210, आधार 1234 5678 9012"}`
  - **Expected**: `done: true`, `public_id: "JS-..."`, 2 routed tasks (`A` → `PWD`, `B` → `ELEC`). Phone/Aadhaar are masked (`<PHONE>`, `<AADHAAR>`) before any LLM call.

## Step 2 (1:00–2:00) — Geo-Semantic Duplicate Clustering
- **Endpoint**: `POST /grievance`
  - Body: `{"text": "काकादेव में सुबह से पानी नहीं आ रहा है", "lat": 26.4525, "lng": 80.2921}`
  - **Expected**: Joins the existing Kakadeo water-supply cluster (`GET /clusters` shows `size: 16`), keeping its own `public_id` while boosting priority for all 16 tasks.

## Step 3 (2:00–3:00) — Deterministic Priority & SLA Escalation
- **Endpoint**: `POST /priority/refresh` then `GET /tasks?sort=priority`
  - **Expected**: Tasks sorted by `priority_score DESC` with transparent `priority_breakdown` (`severity`, `cluster_bonus`, `age_bonus`, `recurrence_bonus`, `overdue_bonus`), `sla_due_at`, and `overdue` flags.

## Step 4 (3:00–4:00) — Root-Cause Recurrence Detection
- **Endpoint**: `POST /rootcause/run` then `GET /rootcause/alerts`
  - **Expected**: `Road-GT-Rd-07` is flagged with recurrence score and an AI-drafted hypothesis labeled `"AI-generated suggestion: officer to confirm"`.
- **Endpoint**: `POST /rootcause/alerts/{id}/decision`
  - Body: `{"decision": "accept", "officer": "eng_kanpur", "note": "Schedule sub-base inspection"}`
  - **Expected**: Status becomes `"accepted"` and logged to `audit_log`.

## Step 5 (4:00–5:00) — Adaptive Pre-Closure Verification
- **Endpoint**: `POST /tasks/{id}/evidence` (`kind="after"`, upload `after_wrong_location.jpg`)
  - **Expected**: `outcome: "review"` with reason `"Photo GPS is inconsistent with complaint location..."`.
- **Endpoint**: `POST /tasks/{id}/evidence` (`kind="after"`, upload `after_good.jpg`) + `POST /tasks/{id}/citizen-confirm` (`{"resolved": true}`)
  - **Expected**: `outcome: "approve"` and task closes.
