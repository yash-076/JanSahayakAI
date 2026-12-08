-- Durable inbound processing, isolated channel drafts and an outbound delivery ledger.
CREATE TABLE IF NOT EXISTS channel_conversations (
    id UUID PRIMARY KEY,
    channel TEXT NOT NULL CHECK (channel IN ('whatsapp', 'voice')),
    external_key TEXT NOT NULL,
    peer TEXT NOT NULL,
    sender TEXT NOT NULL,
    state JSONB NOT NULL DEFAULT '{}'::jsonb,
    version INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(channel, external_key)
);
CREATE TABLE IF NOT EXISTS channel_events (
    id BIGSERIAL PRIMARY KEY,
    event_key TEXT NOT NULL UNIQUE,
    conversation_id UUID NOT NULL REFERENCES channel_conversations(id),
    kind TEXT NOT NULL,
    turn INT,
    payload JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INT NOT NULL DEFAULT 0,
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_channel_events_queue ON channel_events(id) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS idx_channel_events_conversation ON channel_events(conversation_id, id);
CREATE TABLE IF NOT EXISTS channel_outbox (
    id UUID PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES channel_conversations(id),
    event_id BIGINT NOT NULL UNIQUE REFERENCES channel_events(id),
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    message_sid TEXT UNIQUE,
    error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_channel_outbox_pending ON channel_outbox(created_at) WHERE status = 'pending';
CREATE TABLE IF NOT EXISTS channel_audio (
    id UUID PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES channel_conversations(id),
    version INT NOT NULL,
    audio BYTEA NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '30 minutes',
    UNIQUE(conversation_id, version)
);
CREATE TABLE IF NOT EXISTS channel_worker_health (
    name TEXT PRIMARY KEY,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
