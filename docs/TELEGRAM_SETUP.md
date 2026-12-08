# Telegram complaint bot

This integration talks directly to Telegram's Bot API using polling. A running
backend with internet access and PostgreSQL is sufficient; no public HTTPS URL,
webhook, tunnel, Twilio account or extra Python package is required.

## Activate

1. In Telegram, open the verified [@BotFather](https://t.me/BotFather), send
   `/newbot`, and choose a name and an available username ending in `bot`.
2. Copy the token into the project-root backend `.env` (never into `web/` or chat):

   ```dotenv
   TELEGRAM_ENABLED=true
   TELEGRAM_BOT_TOKEN=YOUR_BOTFATHER_TOKEN
   ```

3. Apply the additive migration and start the project:

   ```sh
   .venv/bin/python -m db.migrate
   python3 run.py
   ```

4. Open `https://t.me/YOUR_BOT_USERNAME`, press Start, reply `AGREE`, then
   describe a civic issue. Confirm a proposed map match or attach a location
   pin for the **issue site**. If map lookup cannot find the area, confirm the
   written address with `1`. When asked for an address, a postal PIN plus area
   and city can be confirmed without an external map lookup; coordinates remain
   unverified. The reply includes a complaint reference once
   registration completes. Existing routing and officer/tracking views show
   the Telegram source.

Use `/english`, `/hindi`, `/help`, `/new` and `/cancel`. Bhojpuri and Awadhi can
also be selected by typing their names. One voice note or photo per message is
supported. The bot asks for transcript/photo-draft confirmation before proceeding.
Documents, videos and stickers are unsupported. Groups, channels, edited messages
and bot senders are ignored. A venue location is accepted as an issue pin.

## Operation

The FastAPI lifespan starts both polling and the durable inbox/outbox worker when
Telegram is enabled and the token is configured. `/channels/telegram/status`
reports configuration and the recent polling heartbeat without showing credentials.
A heartbeat confirms polling, not successful end-to-end delivery.

Use this token with only this application. If previously configured with a webhook,
remove that webhook using Telegram's `deleteWebhook` method (without dropping
pending updates) before polling. Polling and webhooks cannot run together. Stop
other applications polling the same bot. Database locks serialize this app's
pollers across processes; a single backend process is simplest for local use.

Update IDs and the polling cursor commit with the inbox, so redelivered updates
are deduplicated. Telegram uses separate `telegram_queued` / `telegram_pending`
queue states so older Twilio deployments sharing the database cannot consume its
inputs or replies. Complaint registration and the pending reply commit together.
An interrupted outbound request is held as `unknown` and not automatically resent;
Telegram does not offer an idempotency key for `sendMessage`. Do not assume a sent
message was read. Existing unknown replies need operator investigation.

Disabling Telegram stops new polling/processing/delivery after restart. Old drafts
remain in PostgreSQL. A new bot has a separate cursor and separate conversations.
Keep the backend running to receive messages; Telegram retains pending updates
for at most 24 hours. Local `.env` is ignored by Git; deployed backends require
these settings in their server environment. Never enable HTTP request URL debug
logging: Telegram embeds the bot token in API URLs. Revoke a leaked token through
BotFather.

Consent is requested before AI/media processing. Draft text, chat IDs, file IDs
and channel state are stored in the backend database. Existing AI/speech/vision
providers and their usage charges still apply; configure their credentials as
for the web intake. Configure database access and retention for production.

API reference: [Telegram Bot API](https://core.telegram.org/bots/api).

## Private tracking on Telegram and the website

- `/mycomplaints` lists only the sender's complaints; `/mycomplaints 2` shows
  the next page. Ownership includes the bot ID and Telegram user ID.
- `/track JS-1000` returns the status, department work and service target only
  when the complaint belongs to that sender. Unknown and foreign references
  receive the same denial. Tracking commands preserve an in-progress draft.
- `/login` issues a random, one-use website login code valid for five minutes.
  Open the citizen portal and paste this code into its sign-in form. Website
  submissions then belong to that same Telegram identity, and both channels
  can list them. Codes and session tokens are hashed in the database.
- Website sessions expire after 24 hours and are kept in the browser tab's
  session storage, never in a URL. Sign out revokes the server session. Use
  HTTPS for the frontend and API on hosted deployments; keep browser scripts
  trusted, since a script running on the site can access session storage.
- Officer/admin screens require a separate server-configured `STAFF_ACCESS_KEY`
  (at least 20 characters; use a randomly generated key). Enter that key in
  the staff sign-in form. A citizen's Telegram login cannot access broad
  complaint searches, audit exports, clusters or administrative mutations.
- Citizens may submit before evidence and confirm/dispute their own task's
  resolution. After evidence and operational updates require staff access.
  Private tracking excludes other reporters' references, task IDs, resolution
  notes and raw audit details, including when complaints share duplicate work.

Apply migration `013_private_tracking.sql` using `python -m db.migrate` and
restart **every hosted backend** serving the website. The local backend's auth
cannot protect an older public deployment. Do not expose the database directly
to browser clients. Auth defaults to enforced; there is no anonymous fallback.

Existing Telegram ownership is recovered only from durable conversation and
processing audit records. Historical anonymous website, WhatsApp and phone
complaints have no proven Telegram owner and remain available to authorized
staff, not claimable by entering a reference. They are not assigned to whichever
user requests them first. Keep the staff access key separate from bot credentials.

## Mobile/account diagnostics

Send `/ping` in the bot's direct chat. It uses no AI and preserves complaint
drafts. The reply includes an anonymous account marker: matching markers on two
devices mean the bot sees the same Telegram account; different markers mean
separate identities and separate complaint lists. The marker is not a login code
and changes if the bot token is rotated.

Polling records ignored update IDs and reason categories in server logs, without
message contents or Telegram account IDs. Private user messages remain supported
regardless of which Telegram client sent them. Groups and bot senders remain
excluded. Production hosting is not required for phone users, but the local
backend must stay awake, running and online to answer.

### HTTP 409: another receiver is consuming messages

Telegram may reject `getUpdates` with `409 Conflict: terminated by other
getUpdates request`. Separate receivers using the same token can take updates
before this backend sees them; this can look like only one account works. The
poller now reports this conflict explicitly without logging credentials.

Stop the other receiver. If it cannot be located, use BotFather's `/revoke` flow
for this bot, obtain the replacement token, and update only this backend's
`TELEGRAM_BOT_TOKEN`. Restart the backend and test `/ping` from both accounts.
Do not give the replacement token to another polling application. Rotation keeps
the bot ID, so existing complaint ownership and website sessions are preserved;
only the anonymous `/ping` marker changes. Do not drop pending updates or reset
the durable cursor to diagnose this error.
