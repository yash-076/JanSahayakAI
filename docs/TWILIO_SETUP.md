# Twilio WhatsApp and phone complaint intake

The implementation is ready for configuration. A Twilio sender/voice number and a
public HTTPS backend URL are still required. Localhost cannot receive Twilio's
webhooks. No real WhatsApp messages or calls were sent during automated tests.

## 1. Credentials and backend

The supplied Account SID and credential are stored only in the ignored backend
`.env`, with live channels disabled. Rotate the exposed credential in Twilio and
replace `TWILIO_AUTH_TOKEN` before activation. The AC-prefixed SID is an Account
SID; the associated secret must be its **Account Auth Token**, not an SK-prefixed
API key secret. This implementation uses Twilio's default Account Auth Token
webhook signatures.

Use [twilio.env.example](twilio.env.example) to complete the existing `.env`.
`TWILIO_PUBLIC_BASE_URL` must be the exact public HTTPS **backend origin**, with no
path, query, custom port or trailing slash. Use your HTTPS deployment or a tunnel
to backend port 8000. It is separate from the frontend's public URL. Do not use
`VITE_*` variables for credentials. Never disable webhook signature checks.

Apply the additive migration, then run the project:

```sh
.venv/bin/python -m db.migrate
python3 run.py
```

Keep `TWILIO_ENABLED=false` until the external setup below is complete. Set it to
`true` and restart the backend to activate. The FastAPI lifespan starts a durable
worker only when credentials, HTTPS origin and at least one sender are configured.
The worker can also run as a separate process with
`.venv/bin/python -m app.channels.worker`; inbox/outbox locks support more than one
worker, although the demo needs only the automatic worker.

## 2. WhatsApp Sandbox

1. Open Twilio Console → Messaging → Try out WhatsApp / WhatsApp Sandbox.
2. Activate the Sandbox. From the test phone, send the exact `join <code>` message
   shown by Twilio to its displayed Sandbox number. Each test participant must join.
3. Set `TWILIO_WHATSAPP_FROM=whatsapp:+<the displayed Sandbox number>`.
4. In Sandbox settings, set **When a message comes in** to **HTTP POST**:
   `https://YOUR_BACKEND/webhooks/twilio/whatsapp`.
   In the newer **Tryout UI**, open **Auto-reply settings**, change **Standard**
   to **Custom**, and enter that same webhook URL using POST. Leaving Standard
   selected produces Twilio's hosted sample reply instead of invoking this app.
5. Enable the integration and send a complaint from the joined phone.

The user is asked to reply `AGREE` / `सहमत` before content reaches AI providers.
The initial input is buffered, so it need not be sent again after consent. Users
can send text, one supported voice note or one JPEG/PNG public-infrastructure
photo at a time. Transcript/photo drafts must be confirmed with `1`, repeated
with `2`, or corrected by typing. Select a map candidate by number, send `9` to
provide a different landmark, or share the **issue site's** location pin. There
is no skip-location path. Follow-up questions reuse the web intake service.

`NEW` starts a fresh complaint; `CANCEL` discards the unregistered draft.
`English`, `Hindi`, `Bhojpuri` and `Awadhi` select the dialect. Regional audio uses
the existing Hindi-compatible Sarvam pathway and remains a trial. Text and media
limits follow the existing intake limits; use short supported audio notes.

Replies use the REST Messages API after webhook acknowledgement. They are sent
only in response to inbound user events, with a conservative 23-hour cutoff for
stale jobs. Free-form replies outside WhatsApp's customer-service window require
approved templates; proactive notifications are not implemented. Sandbox/trial
restrictions and provider charges depend on the account; Sarvam credits do not
cover Twilio usage.

## 3. Phone calls

1. Select a Twilio number with inbound Voice capability. Provisioning/number
   charges and geographic restrictions depend on your account.
2. Set `TWILIO_PHONE_NUMBER=+<that number>` in E.164 format.
3. Twilio Console → Phone Numbers → the number → Voice configuration →
   **A call comes in** → Webhook → **HTTP POST**:
   `https://YOUR_BACKEND/webhooks/twilio/voice`.
4. Enable/restart, then make an inbound call to test. Trial-account restrictions
   may require verified calling numbers.

For **Try out Voice → Start a call → Custom**, use the same public backend URL:
`https://YOUR_BACKEND/webhooks/twilio/voice`. The initial endpoint accepts Twilio's
signed GET query parameters or signed form-encoded POST. Outbound calls identify
the configured Twilio number in `From` and the external participant in `To`;
inbound calls use the reverse order. Subsequent generated callbacks use POST.
This supports externally initiated Twilio demo calls; the app itself does not
initiate calls. No call is placed by connecting or testing this code.

Do not test the webhook by sending JSON through Swagger: that correctly returns
415 because it is not a Twilio form webhook. A plain browser GET without Twilio's
signature returns 403 when configured. In Twilio's call **Request Inspector**,
verify that the requested URL is the backend voice endpoint and inspect its
response code. If the call has no request to this URL, changing this handler
cannot fix the Console configuration or a call that never reached the webhook.
These changes do not shorten the consent/recording/confirmation flow or guarantee
a 15–20 second completed complaint.

The greeting discloses recording and AI processing. Press `1` for Hindi, `2` for
English, `3` for Bhojpuri, or `4` for Awadhi to consent. Otherwise hang up.
Record up to 55 seconds per turn; press `#` to finish. Completed recording
callbacks queue Sarvam transcription. Stay on the line while processing runs.
Confirm the transcript with `1` or repeat with `2`, then select the spoken map
candidate by number. Supply a clearer landmark/district if no reliable match is
found. A call cannot register an unlocated complaint. Failure to resolve the
location leaves a draft; use the citizen website or WhatsApp pin flow if needed.

Dynamic prompts use the configured Sarvam female voice (currently Aparna).
Bootstrap prompts and synthesis failures use Twilio's female Polly Aditi voice.
Prompt WAVs have short-lived signed URLs; raw call recordings are not copied to
local storage. Caller identity must be available in E.164 format. The call reads
the complaint reference on success; this integration does not send SMS, initiate
outbound calls, or bridge drafts between different channels. If a caller hangs
up during processing, the resulting prompt cannot be delivered on that call.

The app generates recording, keypad, polling, audio and delivery callback URLs;
you only enter the two initial webhook URLs in the Console. These generated
callbacks must also be reachable at the same public origin. Do not change their
URL/query encoding in a reverse proxy. If the tunnel URL changes, update the
backend `.env` and both Console URLs together.

## 4. Operations and limits

Open `/admin/channels` to inspect configuration readiness, worker heartbeat,
inbound processing counts and WhatsApp delivery counts. The page contains no
credential values or contact/message records. Configured does not mean a real
carrier test has passed. It retains the app's existing demo admin model, not
production access control. Citizen WhatsApp/call links appear only when the
channel is configured and the worker has a recent heartbeat.

Each incoming MessageSid/RecordingSid or call keypad turn is idempotent. Draft,
complaint/task creation, audit and the pending WhatsApp reply commit together.
Failures roll back partial registration and retry up to three attempts. Duplicate
webhook deliveries do not register duplicate complaints. A failed input leaves
the earlier draft intact. Every new registered complaint still needs a confirmed
location and uses the same multi-department routing/verification flow.

Outbound delivery has a separate ledger. A timeout or interrupted send is marked
`unknown` and is **not blindly resent**: check the Twilio message logs first.
Signed delivery callbacks can resolve unknown states and cannot downgrade
`delivered`/`read` to an earlier state. Inputs stalled beyond the reply window
still retain their local processing record; no template message is sent.

Signature checks include the exact configured HTTPS URL, all form parameters and
AccountSid; expected sender numbers are checked as well. Media fetches are
restricted to this account's Twilio media resources. Redirects are restricted to
known Twilio media hosts, with account credentials stripped on redirects. Byte
limits apply while streaming. The integration handles Twilio's default form
webhooks; Event Streams JSON and shared-key signature modes are not implemented.

Retention: raw event text, peer identifiers and channel drafts are stored in the
backend database for processing, in addition to existing grievance records.
Temporary synthesized prompt audio expires after 30 minutes and is purged by the
worker. Recordings/media can remain in Twilio under your account settings;
configure provider and database retention/access rules before production. Phone
numbers do not go into audit details or model prompts. Text is PII-masked before
LLM calls; audio/photos necessarily reach their configured providers after
consent. Automatic image face/document redaction is not implemented.

## Verification

```sh
LLM_PROVIDER=mock STT_PROVIDER=mock EMBEDDINGS=fake DATABASE_URL='' \
  .venv/bin/python -m pytest -q
JANSAHAYAK_DB_TESTS=1 EMBEDDINGS=fake \
  .venv/bin/python -m pytest tests/test_channels_database.py -q
```

The opt-in migrated-database test uses synthetic signed callbacks, mocks all
Twilio sending/media and AI/speech calls, exercises both channels through shared
routing, tests duplicate handling, signed audio, delivery status order and
rollback/retry after partial task creation. All synthetic data is rolled back;
sequence numbers may advance. It skips if real queued channel work exists.
A real incoming WhatsApp message and call remain necessary after external setup.

References: [Twilio WhatsApp quickstart](https://www.twilio.com/docs/whatsapp/quickstart),
[webhook signatures](https://www.twilio.com/docs/usage/webhooks/webhooks-security),
[recording callbacks](https://www.twilio.com/docs/voice/twiml/record),
[call webhook timing](https://www.twilio.com/docs/usage/webhooks/webhooks-connection-overrides),
[female TTS voices](https://www.twilio.com/docs/voice/twiml/say/text-speech).
