# JanSahayak AI live demonstration

## Start and prepare

1. Configure the backend `.env` as described in `README.md`.
2. Apply additive database changes: `.venv/bin/python -m db.migrate`.
3. Start both services: `python3 run.py`. Stop existing processes on 8000/5173 first.
4. Open `http://localhost:5173`. API docs are at `http://127.0.0.1:8000/docs`.
5. Run tests before filming. Have a public-infrastructure photo and a consented
   Hindi/Awadhi recording ready. Use the actual judging rubric and video outline
   in `docs/HACKATHON_SUBMISSION.md`.

## Citizen intake

- Type: “There is no water supply in Govind Nagar, B Block, since yesterday
  morning. Please inspect the blocked pipe. No immediate safety emergency.”
- Voice: select the spoken dialect, record/upload, and edit the transcript before
  confirming. Explain that Awadhi quality is not validated merely by selecting it.
- Photo: upload a JPEG/PNG up to 5 MB; generate a draft, inspect observations and
  uncertainty, edit the text and add district/address or a map pin.
- The system may ask a follow-up. Submit the missing information; keep the
  returned `JS-...` reference. Photo drafts and voice previews do not create cases.

## Track, act and verify

- Open the returned tracking link. Show separate child tasks, the configured desk,
  the SLA target and history. A historical interval appears only with sufficient
  comparable verified closures; do not promise a resolution date from a model.
- Open Officer workspace. Search the reference, open a task, inspect priority
  components, assign a team, select in-progress and save an action note.
- Correct the desk or request another department’s assistance when appropriate.
  Escalation requires a reason. Uncertain classifications enter the review inbox.
- Upload before/after evidence. Metadata and vision are signals, not allegations.
  Citizen confirmation and evidence determine closure; unresolved cases reopen.

## Intelligence and quality

- Filter Intelligence by populated district/category. Show daily arrivals versus
  recorded closures, backlog age, department workload and weekly demand changes.
- Inspect related complaints. Each citizen keeps their own reference.
- Run recurrence detection if repeat-repair data exists; hypotheses are suggestions
  and require officer acceptance/rejection with a note.
- Quality & trust accepts consented recordings with human references, computes WER
  and saves aggregate metrics. A live classification benchmark also measures
  expected-desk inclusion, critical recall and model analysis latency. Export the
  real results. Synthetic starter examples are not field-validation evidence.

## Optional existing synthetic dataset

`db.seed` remains available for deliberate demo preparation. It writes many records
and uses deterministic fake embeddings in mock mode. Use a separate demo database,
not a live citizen dataset. Never describe this dataset as actual government data.

```sh
.venv/bin/python -m db.seed --mock
```

See `ARCHITECTURE.md` for current limits and production requirements.

### Coordinated-department demonstration

Use a complaint that explicitly describes both responsibilities: “A leaking water
main has washed away the road surface and left a large pothole. Please fix the
pipe and restore the road.” Confirm its location. Show WATER and PWD work under
one complaint reference, with the routing explanation. In the officer drawer,
enter an acting officer and action reason, select additional departments and use
“Send to selected departments.” Show the linked work and the destination queues;
repeat to demonstrate that active referrals are reused. Select “District admin”
and escalate, then show the authority filter and audit timeline. Clarify that
the demo uses self-reported officers and internal queues, not authenticated
government accounts or external dispatch. Do not claim this single example
establishes general routing accuracy.

### Optional WhatsApp and call intake demonstration

Only include live carrier interaction after the sender/phone number and public
HTTPS backend are configured and tested with your own consented participant.
Before that, show `/admin/channels` honestly as awaiting external activation and
use the saved signed-webhook database test as engineering evidence.

WhatsApp: send a complaint about a leaking main damaging the road, consent to AI,
confirm any voice/photo draft, and share the issue pin or select the grounded map
candidate. Show the returned reference and WATER/PWD tasks in the officer portal,
including the WhatsApp source label and compact location box.

Phone: call the configured number, consent/select a language, record the issue,
confirm the spoken transcript and select the location. Stay on the line until the
reference is read. Show that the phone-call complaint reaches the same desk
queues and tracking page. Do not claim an SMS was sent or a live call succeeded
when demonstrating only mocked webhook tests. Regional audio remains a trial.
