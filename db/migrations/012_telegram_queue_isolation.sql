-- Legacy Twilio workers query only queued/pending. Keep Telegram invisible to
-- those workers when an older deployed backend shares this database.
UPDATE channel_events e SET status = 'telegram_queued'
FROM channel_conversations c
WHERE e.conversation_id = c.id AND c.channel = 'telegram' AND e.status = 'queued';
UPDATE channel_outbox o SET status = 'telegram_pending'
FROM channel_conversations c
WHERE o.conversation_id = c.id AND c.channel = 'telegram' AND o.status = 'pending';
CREATE INDEX IF NOT EXISTS idx_telegram_events_queue ON channel_events(id)
    WHERE status = 'telegram_queued';
CREATE INDEX IF NOT EXISTS idx_telegram_outbox_pending ON channel_outbox(created_at)
    WHERE status = 'telegram_pending';
