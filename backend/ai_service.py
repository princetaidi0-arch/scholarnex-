import json
import uuid
from datetime import datetime, timedelta, timezone

from .ai import AIConfigurationError, AIProviderError, ask_provider, retrieve_chunks
from .database import immediate_transaction, utc_now


NIGERIA_TIMEZONE = timezone(timedelta(hours=1))


class QuotaExceededError(Exception):
    def __init__(self, limit, used):
        super().__init__("Your daily AI question allowance has been reached.")
        self.limit = limit
        self.used = used


def _daily_usage_date():
    return datetime.now(NIGERIA_TIMEZONE).date().isoformat()


def usage_status(connection, user_id, config):
    day = _daily_usage_date()
    subscription = connection.execute(
        "SELECT status, expires_at FROM subscriptions WHERE user_id = ?", (user_id,)
    ).fetchone()
    is_premium = bool(
        subscription
        and subscription["status"] == "active"
        and subscription["expires_at"] > utc_now()
    )
    limit = config.ai_premium_daily_limit if is_premium else config.ai_free_daily_limit
    used = connection.execute(
        """
        SELECT COUNT(*) AS used FROM ai_usage
        WHERE user_id = ? AND usage_date = ? AND status IN ('reserved', 'successful')
        """,
        (user_id, day),
    ).fetchone()["used"]
    return {
        "tier": "premium" if is_premium else "free",
        "used": used,
        "limit": limit,
        "remaining": max(0, limit - used),
        "usageDate": day,
    }


def _parse_conversation_id(value):
    if value is None:
        return str(uuid.uuid4()), True
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Conversation ID is invalid.")
    try:
        normalized = str(uuid.UUID(value))
    except ValueError as error:
        raise ValueError("Conversation ID is invalid.") from error
    return normalized, False


def answer_question(connection, config, user_id, question, conversation_id=None):
    if not isinstance(question, str):
        raise ValueError("Enter an academic question.")
    question = question.strip()
    if not question or len(question) > 6000:
        raise ValueError("Question must be between 1 and 6000 characters.")
    if not config.ai_api_key:
        raise AIConfigurationError(
            "The AI tutor is unavailable until the server administrator configures AI_API_KEY."
        )

    conversation_id, is_new = _parse_conversation_id(conversation_id)
    day = _daily_usage_date()
    now = utc_now()
    usage_id = str(uuid.uuid4())
    with immediate_transaction(connection):
        account = connection.execute(
            "SELECT id, suspended_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if not account or account["suspended_at"] is not None:
            raise PermissionError("This account cannot use the AI tutor.")
        subscription = connection.execute(
            "SELECT status, expires_at FROM subscriptions WHERE user_id = ?", (user_id,)
        ).fetchone()
        is_premium = bool(
            subscription
            and subscription["status"] == "active"
            and subscription["expires_at"] > now
        )
        limit = config.ai_premium_daily_limit if is_premium else config.ai_free_daily_limit
        used = connection.execute(
            """
            SELECT COUNT(*) AS used FROM ai_usage
            WHERE user_id = ? AND usage_date = ? AND status IN ('reserved', 'successful')
            """,
            (user_id, day),
        ).fetchone()["used"]
        if used >= limit:
            raise QuotaExceededError(limit, used)

        if is_new:
            connection.execute(
                """
                INSERT INTO ai_conversations
                    (id, user_id, title, messages_json, created_at, updated_at)
                VALUES (?, ?, ?, '[]', ?, ?)
                """,
                (conversation_id, user_id, question[:80], now, now),
            )
            previous_messages = []
        else:
            conversation = connection.execute(
                """
                SELECT messages_json FROM ai_conversations
                WHERE id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            ).fetchone()
            if not conversation:
                raise ValueError("Conversation was not found.")
            try:
                previous_messages = json.loads(conversation["messages_json"])
            except json.JSONDecodeError as error:
                raise RuntimeError("Stored conversation history is invalid.") from error
            if not isinstance(previous_messages, list):
                raise RuntimeError("Stored conversation history is invalid.")
        connection.execute(
            """
            INSERT INTO ai_usage (id, user_id, conversation_id, usage_date, status, created_at)
            VALUES (?, ?, ?, ?, 'reserved', ?)
            """,
            (usage_id, user_id, conversation_id, day, now),
        )
        retrieved = retrieve_chunks(connection, question, is_premium)

    try:
        answer = ask_provider(config, question, previous_messages, retrieved, is_premium)
    except (AIConfigurationError, AIProviderError):
        with immediate_transaction(connection):
            connection.execute(
                "UPDATE ai_usage SET status = 'failed', finished_at = ? WHERE id = ?",
                (utc_now(), usage_id),
            )
            if is_new:
                connection.execute(
                    """
                    DELETE FROM ai_conversations
                    WHERE id = ? AND messages_json = '[]'
                    """,
                    (conversation_id,),
                )
        raise

    messages = previous_messages + [
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]
    messages = messages[-40:]
    with immediate_transaction(connection):
        connection.execute(
            """
            UPDATE ai_conversations
            SET messages_json = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                json.dumps(messages, ensure_ascii=False, separators=(",", ":")),
                utc_now(),
                conversation_id,
                user_id,
            ),
        )
        connection.execute(
            "UPDATE ai_usage SET status = 'successful', finished_at = ? WHERE id = ?",
            (utc_now(), usage_id),
        )
    final_usage = usage_status(connection, user_id, config)
    return {
        "answer": answer,
        "conversationId": conversation_id,
        "usage": final_usage,
        "sources": [
            {
                "id": row["source_id"],
                "title": row["source_title"],
                "course": row["course_name"],
                "url": row["source_url"],
            }
            for row in retrieved
        ],
    }


def list_conversations(connection, user_id):
    rows = connection.execute(
        """
        SELECT id, title, messages_json, created_at, updated_at
        FROM ai_conversations
        WHERE user_id = ? AND messages_json != '[]'
        ORDER BY updated_at DESC
        LIMIT 30
        """,
        (user_id,),
    ).fetchall()
    conversations = []
    for row in rows:
        try:
            messages = json.loads(row["messages_json"])
        except json.JSONDecodeError as error:
            raise RuntimeError("Stored conversation history is invalid.") from error
        conversations.append(
            {
                "id": row["id"],
                "title": row["title"],
                "messages": messages,
                "updatedAt": row["updated_at"],
            }
        )
    return conversations
