# JanSahayak AI architecture

The scope is **Universal Intake, Triage & Routing Engine**. See
[the challenge brief](CHALLENGE_BRIEF.md). This is a local hackathon demonstration,
not an authenticated government production deployment.

## Application structure

```text
app/
  core/          environment configuration, DB transactions, provider adapter, errors
  intake/        text conversation, photo normalization, PII, Sarvam speech
  routing/       deterministic category mapping, priority, SLA, escalation/referral
  clusters/      geographic + embedding similarity linking
  verification/  repair evidence, metadata/vision signals, citizen confirmation
  rootcause/     recurrence detection and officer-reviewed hypotheses
  intelligence/  operational cohorts, time estimates, workflow, quality metrics
web/src/
  features/
    intake/        citizen complaint composer
    tracking/      citizen timeline and confirmation
    cases/         officer queue and case detail drawer
    intelligence/  trends, backlog, related reports, recurrence, audit
    quality/       speech and classification evaluation
  components/    reusable controls, charts, recorder, map and UI primitives
  hooks/         speech playback lifecycle
  context/       persistent Hindi/English preference
  api.js         backend-only HTTP boundary
  styles.css     responsive shared design system
```

## Shared intake pipeline

```mermaid
flowchart LR
  Text[Typed complaint] --> Confirm[Citizen-reviewed text]
  Audio[Recorded or uploaded audio] --> STT[Sarvam STT]
  STT --> Transcript[Editable transcript]
  Transcript --> Confirm
  Image[Public infrastructure photo] --> Vision[Gemini photo observations]
  Vision --> Draft[Editable draft and uncertainty]
  Draft --> Confirm
  Confirm --> PII[Mask text identifiers]
  PII --> Followup[Ask for missing details]
  Followup --> Extract[Validated issue schema]
  Extract --> Map[Configured category to desk mapping]
  Map --> Evidence[Ground supporting responsibilities in complaint text]
  Evidence --> Fanout[Primary and linked supporting departmental tasks]
  Fanout --> Priority[Priority and fixed SLA target]
  Priority --> Tasks[Persist individual tasks and reference]
  Tasks --> Cluster[Link related complaints]
  Tasks --> Officer[Officer action and verification]
  Officer --> Citizen[Citizen confirmation or reopening]
  Tasks --> Insights[Backlog and demand insights]
```

Raw complaint text remains in the database. Masked text reaches classification
and follow-up models. Photos and audio are sent to their configured external
providers; photo metadata is stripped before analysis. The UI asks for public
infrastructure photos without faces or private documents. There is no claim that
uploaded images have automatic face or document redaction.

## API boundaries

- `POST /speech/transcribe`: preview only; never creates a grievance.
- `POST /intake/photo/analyze`: editable observations/draft only; never auto-submits.
- `POST /intake/start`, `/intake/{id}/reply`: the shared conversational pipeline.
- `GET /catalog`: configured desks, categories and populated districts.
- `GET|POST /tasks/{id}/workflow`: assignment and nonterminal work status.
- `POST /tasks/{id}/refer-many`: transactional linked work for several additional desks; repeats reuse active referrals.
- `POST /tasks/{id}/escalate`: required reason and optional strictly higher `target_level` (1–3).
- `GET /tasks/{id}/estimate`: SLA target plus optional observed closure interval.
- `GET /grievance/{reference}/timeline`: recorded task and grievance actions.
- `GET /intelligence/overview`: consistent district/category cohort summaries.
- `POST /quality/transcripts`, `GET /quality/runs`: measured WER and aggregate history.
- `POST /quality/routing`: live classification, optional desk accuracy, critical recall and latency.

Existing grievance, cluster, verification, escalation, referral, recurrence and
audit endpoints remain available. OpenAPI documentation: `/docs`.

## Consistency and failure handling

Transactions commit together or roll back. Session replies lock the session row.
Workflow updates lock the task. Database triggers record closure timestamps and
synchronize a parent complaint when a task is closed or reopened. Closing a
cluster through the status API cannot bypass individual evidence verification.

Provider failures become readable 503 responses, with CORS retained. Credentials
and provider request details are not returned. Voice failures leave text intake
available. Audio retries do not silently change the transcript into a complaint.
The frontend separates complaint success from optional supporting-photo failure.

## Honest estimates and metrics

The historical estimate requires at least five comparable, currently closed,
verified tasks of the same category, desk and urgency. It displays the median,
observed middle 50% interval and sample count. Explicit seed/demo channels are
excluded. Older unlabelled development data cannot be automatically certified as
real operational data; do not treat this workspace as an independent field study.

Demand flags compare the most recent seven days with the previous seven days:
at least three arrivals and a 50% increase, or a previously empty baseline.
Dates use Asia/Kolkata. Seasonal forecasting is not claimed. Older closed cases
without closure timestamps do not contribute to closure trends.

WER uses normalized word edit distance and can exceed 100% due to insertions.
Transcripts/recordings are not stored by the evaluation tool; aggregate counts
are stored. Dialect selection does not establish Awadhi accuracy. Routing scores
measure inclusion of the expected category/desk in the supplied examples, not a
representative population. Small/synthetic test sets are labeled accordingly.
Potential time savings are a scenario estimate from a supplied manual baseline
and measured model latency; they exclude review and resolution.

## Path to production

Before public deployment, replace demo workspace switching and self-reported
actor names with authenticated citizens/officers, role and district authorization,
and ownership checks on tracking, evidence and actions. Add rate limits, abuse
controls, idempotency keys and a documented retention/deletion policy. Review
provider data-processing terms, applicable privacy obligations, and official desk
mappings with the participating department.

For scale, use a connection pool, bounded query pagination and DB aggregation,
background queues for expensive media/embedding work, durable object storage,
request tracing and independent evaluation datasets. The current prototype uses
per-request connections and in-process speech cache and is not load-tested for
statewide traffic. Official CM Helpline/Jansunwai integration has not been built.

Seasonal context additionally supports an equal month-to-date comparison with the
prior year. It appears only for categories with at least five records in that
prior-year window. This is a descriptive comparison, not a seasonal forecast or
proof of a seasonal cause. Insufficient history is explicitly shown.

## Location from text and speech

`POST /location/resolve` extracts literal place/landmark evidence from masked text
or a corrected speech transcript. An explicit city in the message overrides the
fallback district hint. It searches a configurable Photon-compatible endpoint for
map coordinates; the language model is not asked to generate coordinates.

The citizen must confirm a candidate or tag an issue-location map pin before
registration. Written text alone cannot bypass this requirement. Unresolved
lookups require a manual pin or more detail. A location may also be confirmed
during a follow-up reply. Its coordinates, source and precision
are saved in the session and grievance, and displayed in tracking/officer maps.
Changing a geocoded location can clear it and return to lookup; an explicitly
placed map pin takes precedence. New complaints reset old pins.

Lettered blocks may not be indexed by map providers. Lookups can use the named
locality instead, label the result approximate, and require the citizen to refine
it. Unrelated fuzzy results are filtered. Vague phrases such as “my house” without
a named location, multiple issue locations, missing map coverage and provider
outages never cause an invented coordinate. Area/city/street-only suggestions are
not assigned an exact ward or used as exact-location duplicate-cluster anchors.

The default geocoder is the [Photon demo service](https://github.com/komoot/photon),
which permits modest usage but has no availability guarantee. Requests are
serialized at one per second and cached for 24 hours (256 entries per process).
Only extracted place queries go to it, not the complete complaint or API keys.
OpenStreetMap/Photon attribution appears beside results. Configure `GEOCODER_URL`
with a private or contracted Photon-compatible service for larger deployments.

## Multi-department coordination

The extraction schema represents independent issues and supporting actions needed
for the same issue. Categories map to configured departments; the model cannot
invent desks. A supporting action needs a verbatim evidence quote present in the
masked complaint and sufficient confidence at action, issue and complaint levels.
Unsupported proposals flag the primary task for review. Same-department actions
merge; responsibilities already represented by primary issues are not duplicated.
The citizen keeps one complaint reference across every departmental task.

Officers can refer work to several additional desks without abandoning the
original desk's responsibility. Referrals lock the parent while allocating unique
suffixes and reuse active referrals for the same source task and destination.
Every selected desk commits together or the batch rolls back. Completed source
work cannot be referred or escalated. Each supporting task retains its reason,
source link, progress, SLA and verification. Parent closure waits for every task.

Upward escalation is separate from referral: choose Department head (1), District
admin (2), or Field audit (3), strictly above the current level. The officer queue
filters by department and authority level. Both actions record actor, reason and
history in the complaint timeline. These are internal workspace queues, not
external government dispatch integrations. Acting-officer fields remain demo
identities; production authentication and role/jurisdiction authorization are
still required before a real deployment.

Verification: `JANSAHAYAK_DB_TESTS=1 EMBEDDINGS=fake .venv/bin/python -m pytest
 tests/test_coordination_database.py -q` runs the opt-in migrated-database check
and rolls back synthetic complaints, tasks and audit records. Database sequence
numbers can advance even when test records roll back.

## Portal boundaries

`web/src/layouts` contains a portal selector and separate citizen, officer and
admin layouts. Citizens use a public header for intake and tracking; officers
use a case-management sidebar for work, human review and escalations; admins use
an oversight sidebar for analytics, clusters, recurrence, audit and quality.
React Router nests each feature under its layout. Review/analytics tabs use the
same canonical URLs as sidebar links, so deep links and browser history agree.
Legacy tracking and quality links redirect with query parameters intact.
This separation is presentation and navigation, not authentication or server-side
role authorization. The role selector identifies the prototype as a demo.

## WhatsApp and call ingestion

`app/channels` validates Twilio form signatures and account/recipient numbers,
then acknowledges durable inbound events quickly. Migration007 stores channel
conversations, idempotent events, the WhatsApp outbox and temporary synthesized
prompt audio. A lifespan worker processes inputs using conversation locks and
transaction savepoints. Existing intake sessions start only after explicit
content and map/pin confirmation, with channel provenance preserved. They use
the same masking, categorization, departmental support, priority and verification
services as web complaints. Input retries roll back partial task creation.

Phone audio is transcribed with Sarvam after the completed-recording callback;
TwiML polling waits for the next transcript/confirmation/location prompt.
Synthesized Sarvam prompts are accessed with expiring HMAC URLs; Polly Aditi is
the female fallback. WhatsApp replies commit to an outbox separately from delivery.
An interrupted delivery is held as unknown, not blindly resent. Callback delivery
states advance monotonically. All replies are responses to inbound users; no
outbound calls, SMS or proactive template campaigns are implemented.

Credentials are server-only. The user still needs to provision/join a Sandbox or
approved WhatsApp sender, select a Voice-capable number and configure a public
HTTPS backend origin. Integration is disabled until those exist; readiness does
not imply a successful real carrier test. See [Twilio setup](TWILIO_SETUP.md) for
configuration, retention, dialect limits and production boundaries.

### Flood-related shared responsibility

The taxonomy includes `flooding`, defaulting to WATER under this project's
configured routing policy (migration008). A still-unrepaired fallen electricity
pole explicitly caused by flooding can therefore have an ELEC primary task and a
WATER supporting task to assess flood impact and coordinate safe site access.
Current water conditions and whether wires are energized remain unconfirmed
unless stated. Negated or explicitly resolved flood context should not generate
new flood work. This default must be reviewed against local flood-response
jurisdiction before production. Mapping updates preserve existing operator
configuration. Existing complaint decisions are not retrospectively overwritten.
The quality benchmark counts evidence-grounded supporting work through the same
planning function used during complaint registration.
