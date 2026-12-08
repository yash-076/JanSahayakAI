# JanSahayak AI

Create a Python virtual environment, install `requirements.txt`, and run `npm ci`
inside `web/` for a fresh checkout. The current checkout already has dependencies.

Keep backend configuration in `.env` at the project root:

```dotenv
DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/DATABASE
LLM_PROVIDER=gemini
GOOGLE_API_KEY=YOUR_KEY
GEMINI_MODEL=gemini-3.5-flash-lite
CORS_ORIGINS=http://localhost:5173
```

Use a model available to your Google account. Set speech credentials and
`STT_PROVIDER=sarvam`, `STT_PROVIDER=groq`, or `STT_PROVIDER=openai` to enable real audio transcription.
Sarvam uses `SARVAM_API_KEY` and optionally `SARVAM_STT_MODEL` (default `saaras:v4`).
Its integration follows the [Sarvam REST API](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe).
The default speech provider is `mock`.

For Sarvam speech input and spoken assistant replies, add these settings to the
backend `.env` (keep your real key private):

```dotenv
STT_PROVIDER=sarvam
SARVAM_API_KEY=YOUR_SARVAM_KEY
SARVAM_STT_MODEL=saaras:v4
SARVAM_TTS_MODEL=bulbul:v4-flash
SARVAM_TTS_SPEAKER=aparna_hi_customer
```

The microphone and audio upload use Sarvam speech-to-text. Assistant questions
and the Listen button use `POST /speech/synthesize` for Hindi/English WAV audio.
Mute stops playback and automatic synthesis. Spoken replies are cached in backend
memory (32 entries, cleared on restart) so repeating a reply saves credits.
Text is masked before speech synthesis. Failed synthesis leaves the text visible.
The [text-to-speech API](https://docs.sarvam.ai/api-reference/text-to-speech/convert)
uses the same account key as transcription. Your account's available credits are
consumed automatically; monitor them in the
[Sarvam dashboard](https://indus.sarvam.ai).

Apply the idempotent schema and additive migrations, then run both services from
the project root:

```sh
.venv/bin/python -m db.migrate
python3 run.py
```

The launcher connects the frontend to port 8000 explicitly and stops both services
when you press Ctrl+C. Stop any older servers using ports 8000/5173 first.

Alternatively, start the backend separately:

```sh
.venv/bin/python -m uvicorn app.main:app --reload --reload-include .env
```

In another terminal, start the frontend:

```sh
cd web
VITE_API_BASE_URL=http://127.0.0.1:8000 npm run dev -- --host localhost --strictPort
```

Open <http://localhost:5173>. API documentation is at
<http://localhost:8000/docs>; `/health/db` verifies the database connection.
The backend reloads when Python files or `.env` change. The frontend defaults to
`http://localhost:8000`; an optional `web/.env` can set `VITE_API_BASE_URL`.
Never put backend secrets in frontend environment files.

### Gemini works locally but fails in production

Set `LLM_PROVIDER`, `GOOGLE_API_KEY`, and `GEMINI_MODEL` in the backend hosting
service's environment settings; the local `.env` is excluded from Git. Match the
working local model and key, without literal wrapping quotes or extra whitespace.
Rebuild with `requirements.txt` to use the same pinned Gemini SDK versions.
`/health` checks the web process only; it does not call Gemini.

Run this in the deployed backend shell (it makes one synthetic structured AI
request using the intake follow-up schema and may consume API quota):

```sh
python -m app.core.check_ai
```

The command reports package versions, model, key presence and a safe failure
reason. It does not print credentials, provider messages or complaint text.
Production request logs also include `reason=...`:

| Reason | Check |
| --- | --- |
| `unsupported_server_region` | Backend server region/outbound IP eligibility for Gemini, rather than the browser's location. |
| `billing_or_free_tier_restriction` | Google project's free-tier eligibility and billing status. |
| `invalid_api_key` / `api_key_restriction` | Backend key value and its API/IP restrictions in Google Cloud. |
| `model_unavailable` | Production `GEMINI_MODEL` matches the model available to the key. |
| `structured_output_rejected` | Installed SDK versions match locally; the deployed model supports the schema. |
| `quota_or_rate_limit` | Project quotas and current usage. |
| `permission_denied` | Project access and API permissions. |
| `unclassified_provider_error` | Inspect privately with the hosting/provider support team; the classifier could not identify it. |

For the API-key-based Gemini Developer API used here, also check for unexpected
`GOOGLE_GENAI_USE_VERTEXAI` or `GOOGLE_CLOUD_PROJECT` settings that can change SDK
backend selection. See [Google's troubleshooting guide](https://ai.google.dev/gemini-api/docs/troubleshooting).

Run offline backend checks and build the frontend:

```sh
LLM_PROVIDER=mock STT_PROVIDER=mock EMBEDDINGS=fake DATABASE_URL='' .venv/bin/python -m pytest -q
npm --prefix web run build
```

## Workspaces and implementation notes

- `/citizen`: text, corrected voice transcripts, and editable photo complaint drafts.
- `/`: select the citizen, officer or admin portal.
- `/citizen/track`: complaint reference, task progress, time targets, activity and citizen confirmation.
- `/officer`: department/authority queues, review, assignment, multi-department coordination, selected-authority escalation and evidence.
- `/admin`: district/category analytics, backlog age, demand changes, clusters and recurrence.
- `/officer/review`, `/officer/escalations`: dedicated officer queues.
- `/admin/clusters`, `/admin/patterns`, `/admin/audit`: oversight views.
- `/admin/channels`: WhatsApp/call setup readiness, queue health and delivery counts.
- `/admin/quality`: reference-based speech evaluation, labeled routing benchmark and result export.

Frontend implementation is organized under `web/src/features`; shared controls
live under `components`, and speech playback under `hooks`. Backend additions are
in `app/intelligence`, alongside the existing domain modules.

See [architecture and production limits](docs/ARCHITECTURE.md),
[the live demo script](docs/DEMO_SCRIPT.md), and
[submission requirements and judging evidence](docs/HACKATHON_SUBMISSION.md).
Citizen tracking requires a Telegram-issued website session; officer/admin APIs
require a separate staff session. See the private tracking setup below.
Awadhi field accuracy requires consented, independently transcribed recordings.

## Automatic issue-location lookup

Continue with a typed message or confirmed speech transcript to find map matches
for the place named in it. Confirm a suggestion or move the pin; uncertain matches
are labeled approximate. If the place is unclear, give a village/area/landmark and
city/district. The same flow works when location is supplied in a follow-up.

The default uses Photon/OpenStreetMap and requires no new API key. Optional backend
setting: `GEOCODER_URL=https://photon.komoot.io/api/`. See the geocoder usage and
precision notes in `docs/ARCHITECTURE.md`. Apply migration 005 using
`.venv/bin/python -m db.migrate` when updating an older checkout.

An issue location is mandatory for every new registration: either tag a map pin
or confirm a location identified from text/voice. There is no skip-location option.
If automatic lookup fails, choose a pin or provide more detail. Backend validation
also enforces this on direct text/audio submissions. Conversations can remain as
unregistered drafts while waiting for a location; skip replies, AI completeness
and the follow-up question limit cannot bypass the requirement.

## Bhojpuri regional-language trial

Select **भोजपुरी · Bhojpuri (trial)** in Speak it. Bhojpuri is also accepted in
complaint text and regional-language follow-up/classification prompts. The selected
voice dialect is retained with the conversation and supplied to follow-up and
classification steps. Quality & trust can evaluate Bhojpuri recordings separately.

Sarvam's published STT codes do not include a separate Bhojpuri code, so the app
uses the Hindi (`hi-IN`) compatibility pathway. The citizen must review/correct
the transcript; no Bhojpuri speech-accuracy claim has been validated. Spoken replies
use the configured Aparna Hindi voice, not a dedicated native Bhojpuri voice.
See [Sarvam's language-code reference](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/specify-language-codes).

The three portals have separate layouts and navigation. Citizen services use a
public header; officers use the blue case workspace; admins use the purple
oversight workspace. `/track?id=...` and `/quality` still redirect to their new
locations, preserving query parameters. Portal selection controls navigation. Server-side sessions and complaint ownership
checks enforce access independently of the selected portal.

## Twilio intake channels

WhatsApp and inbound phone calls reuse the same confirmed-location intake and
multi-department routing pipeline. See [Twilio setup](docs/TWILIO_SETUP.md) for
the Sandbox/phone number, HTTPS webhook URLs, required environment values and
verification commands. The credentials are backend-only; activation remains off
until the external sender and public URL are configured. The automatic worker
uses PostgreSQL for durable inbox/outbox processing, not in-memory background
jobs. Real inbound carrier testing is still required after activation.

Flood-related complaints can involve multiple desks: `power_fault` → ELEC and
`flooding` → WATER. Apply migration008 and deploy the updated backend for this
taxonomy. The default water desk handles flood-impact coordination in this demo;
confirm jurisdiction before a real deployment. Existing reports need an audited
referral to add newly recognized departmental work.

### Duplicate reports and confirmed resolution

During web intake, submit the complaint before location lookup. Confirm a map
suggestion or pin when available. If map lookup fails or finds no reliable match,
a detected named area, street or landmark can be explicitly confirmed using
**Use this written address**, then **Continue**. These reports retain their
written address with unknown map precision and no invented coordinates; they do
not participate in spatial duplicate matching or hotspots. Confirmation is shown
beside the conversation, and a confirmed location is not requested again.

New strong matches are linked to the earliest report. Each citizen keeps their
reference; the officer queue collapses repeated work by default and shows the
report count. The parent receives a capped frequency bonus and inherits the
highest reported urgency. Officers can review a match in the case drawer and use
**Link a duplicate complaint**, with an officer name and reason.

To close work, enter the officer and action note, then select **Mark work resolved**.
The original reporter confirms on `/citizen/track`; agreement closes the parent
issue and all its duplicate issue tasks. Any linked reporter's disagreement
reopens the group. Without an original-reporter response, the officer-approved
request closes after 48 hours (the worker checks every minute while the backend
is running). A new duplicate or changed work invalidates pending approval.
Unrelated departmental tasks must still finish before their complaint closes.
Evidence/AI assessments cannot independently close work.

Apply migration009 with `.venv/bin/python -m db.migrate` before deploying the new
backend. The worker starts independently of Twilio. Render must remain available
for timely automatic closure; after downtime, overdue requests are processed on
restart. Tracking displays the request and deadline; this change does not send
external WhatsApp/SMS notifications. Tracking references do not grant access: citizen ownership and staff sessions
are checked on the server.

Rollback-only PostgreSQL checks (use an isolated migrated demo database):

```sh
JANSAHAYAK_DB_TESTS=1 EMBEDDINGS=fake .venv/bin/python -m pytest tests/test_duplicate_resolution_database.py -q
```

### Admin geography and automatic root-cause review

`/admin` now shows every registered complaint location: **× resolved**, **○
unresolved**, with department colours and multicolour marks for coordinated
complaints. A complaint is resolved only when all its departmental tasks are
closed. Use map filters or the reference list to inspect overlapping reports.
Missing coordinates are counted and disclosed; approximate pins are labelled.
Charts show department workload, daily arrivals/closures and category demand.

`/admin/patterns` is the RCA workspace. The first automatic run reviews the
previous **45 days**; subsequent windows run every 45 days. Each report covers all
registered references in its window, compares local department hotspots against
the preceding 45 days, and retains evidence, AI hypotheses, priority components,
inspection history and future-impact scenarios. Download the completed report as
JSON. Manual previews preserve the automatic cadence.

Default hotspots require **3 distinct complaint references within 500m of a
reported anchor**, grouped by department. `RCA_RADIUS_M` (10–10000, default500)
and `RCA_MIN_REPORTS` (2–100, default3) configure this. Approximate locations and
unassigned departments contribute to totals but cannot form automatic hotspots.
Duplicates count as reports; independent issue counts are shown separately.

Recurring, reopened, critical or sufficiently unresolved hotspots create an
internal district-authority inspection request. Existing active inspections in
the same area are reused; admins can schedule, escalate to field audit, complete
or dismiss an inspection with a named actor and note. This does not close citizen
complaints or send external notifications. Cause hypotheses require field
confirmation. Future impact uses an unchanged-reporting-rate baseline plus
explicit intervention assumptions, not a validated forecast or measured benefit.

Apply migration010 with `.venv/bin/python -m db.migrate` and restart the backend.
The worker runs independently of Twilio, resumes missed windows after downtime,
and recovers abandoned jobs after a five-minute lease. Scheduled failures retry
after one hour. Backend uptime is required for timely scheduling. Provider
failure yields a labelled rules-based summary rather than fabricated AI output.
These admin APIs require staff sign-in with the server-configured access key.

## Telegram complaint bot

Direct Telegram Bot API integration supports private text, voice notes, photos and
confirmed issue locations through the existing complaint workflow. Polling works
on a local backend without a public webhook URL. See
[Telegram setup](docs/TELEGRAM_SETUP.md) to create a bot with BotFather, configure
`TELEGRAM_BOT_TOKEN` and `TELEGRAM_ENABLED`, migrate, and start the backend.

### Private citizen tracking

Citizen pages now require a one-use code from the Telegram bot's `/login`
command. `/mycomplaints` and `/track JS-1000` scope results to that Telegram
account; website submissions use the same identity. Apply migration 013 and
restart the API. Officer/admin portals require `STAFF_ACCESS_KEY` in the backend
server environment. See [private tracking setup](docs/TELEGRAM_SETUP.md#private-tracking-on-telegram-and-the-website).
