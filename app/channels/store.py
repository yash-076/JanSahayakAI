"""Durable channel identities and idempotent inbound delivery."""
import uuid

from psycopg.types.json import Jsonb
from app.channels.service import initial_state


def conversation(conn, channel, key, peer, sender):
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO channel_conversations(id, channel, external_key, peer, sender, state)
            VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT(channel, external_key) DO NOTHING""",
            (uuid.uuid4(), channel, key, peer, sender, Jsonb(initial_state())))
        cur.execute("SELECT * FROM channel_conversations WHERE channel = %s AND external_key = %s", (channel, key))
        row = cur.fetchone()
        if row["peer"] != peer or row["sender"] != sender:
            raise ValueError("Conversation participant mismatch")
        return row


def enqueue(conn, conv, event_key, kind, payload, turn=None):
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO channel_events(event_key, conversation_id, kind, payload, turn, status)
            VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT(event_key) DO NOTHING RETURNING id""",
            (event_key, conv["id"], kind, Jsonb(payload), turn, "telegram_queued" if conv.get("channel") == "telegram" else "queued"))
        row = cur.fetchone()
        return row["id"] if row else None


def save_state(conn, conv, state):
    with conn.cursor() as cur:
        cur.execute("""UPDATE channel_conversations SET state = %s, version = version + 1,
            updated_at = now() WHERE id = %s RETURNING version""", (Jsonb(state), conv["id"]))
        return cur.fetchone()["version"]
