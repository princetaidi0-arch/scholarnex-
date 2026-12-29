import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_salt BLOB NOT NULL,
    password_hash BLOB NOT NULL,
    role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student', 'admin')),
    suspended_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'free'
        CHECK (status IN ('free', 'active', 'expired')),
    activated_at TEXT,
    expires_at TEXT,
    last_payment_id TEXT REFERENCES payments(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    reference TEXT NOT NULL UNIQUE,
    amount_kobo INTEGER NOT NULL CHECK (amount_kobo = 500000),
    currency TEXT NOT NULL CHECK (currency = 'NGN'),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'successful', 'failed', 'expired')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    successful_at TEXT,
    gateway_transaction_id TEXT UNIQUE,
    failure_reason TEXT,
    activated_at TEXT,
    subscription_expires_at TEXT
);

CREATE TABLE IF NOT EXISTS payment_events (
    id TEXT PRIMARY KEY,
    event_hash TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    reference TEXT,
    payment_id TEXT REFERENCES payments(id) ON DELETE SET NULL,
    processing_status TEXT NOT NULL DEFAULT 'received'
        CHECK (processing_status IN ('received', 'processed', 'ignored', 'failed')),
    result_code TEXT,
    received_at TEXT NOT NULL,
    processed_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    messages_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_usage (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    conversation_id TEXT REFERENCES ai_conversations(id) ON DELETE SET NULL,
    usage_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('reserved', 'successful', 'failed')),
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS academic_chunks (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    source_title TEXT NOT NULL,
    source_url TEXT NOT NULL,
    course_name TEXT NOT NULL DEFAULT '',
    access_tier TEXT NOT NULL DEFAULT 'free' CHECK (access_tier IN ('free', 'premium')),
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (source_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS premium_resources (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    course_name TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    actor_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_limits (
    bucket TEXT NOT NULL,
    subject TEXT NOT NULL,
    window_start INTEGER NOT NULL,
    request_count INTEGER NOT NULL,
    PRIMARY KEY (bucket, subject)
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_status_expiry
    ON subscriptions(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_payments_user_created
    ON payments(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_payments_status_created
    ON payments(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_payment_events_reference
    ON payment_events(reference, received_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_usage_user_date_status
    ON ai_usage(user_id, usage_date, status);
CREATE INDEX IF NOT EXISTS idx_ai_conversations_user_updated
    ON ai_conversations(user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_academic_chunks_source
    ON academic_chunks(source_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_academic_chunks_access
    ON academic_chunks(access_tier, source_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_created
    ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_expiry
    ON auth_sessions(user_id, expires_at);
"""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(database_path):
    if database_path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(database_path)), exist_ok=True)
    connection = sqlite3.connect(database_path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize(database_path):
    with connection_scope(database_path) as connection:
        connection.executescript(SCHEMA)
        if database_path != ":memory:":
            connection.execute("PRAGMA journal_mode = WAL")


@contextmanager
def connection_scope(database_path):
    connection = connect(database_path)
    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def immediate_transaction(connection):
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except Exception:
        connection.rollback()
        raise
    else:
        connection.commit()


def write_audit(connection, actor_id, action, entity_type, entity_id=None, details=None):
    connection.execute(
        """
        INSERT INTO audit_logs
            (id, actor_id, action, entity_type, entity_id, details_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            actor_id,
            action,
            entity_type,
            entity_id,
            json.dumps(details or {}, separators=(",", ":"), ensure_ascii=True),
            utc_now(),
        ),
    )
