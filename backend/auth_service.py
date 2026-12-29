import sqlite3
import uuid

from .database import immediate_transaction, utc_now, write_audit
from .security import hash_password, normalize_email, verify_password


_DUMMY_SALT, _DUMMY_HASH = hash_password("not-a-real-password-for-timing-check")


def register_user(connection, email, password, display_name):
    normalized_email = normalize_email(email)
    if not isinstance(display_name, str):
        raise ValueError("Enter your name.")
    display_name = " ".join(display_name.split())
    if not 1 <= len(display_name) <= 100:
        raise ValueError("Name must be between 1 and 100 characters.")
    salt, password_hash = hash_password(password)
    user_id = str(uuid.uuid4())
    now = utc_now()
    try:
        with immediate_transaction(connection):
            connection.execute(
                """
                INSERT INTO users
                    (id, email, display_name, password_salt, password_hash, role, created_at)
                VALUES (?, ?, ?, ?, ?, 'student', ?)
                """,
                (user_id, normalized_email, display_name, salt, password_hash, now),
            )
            connection.execute(
                """
                INSERT INTO subscriptions (id, user_id, status, updated_at)
                VALUES (?, ?, 'free', ?)
                """,
                (str(uuid.uuid4()), user_id, now),
            )
            write_audit(
                connection,
                user_id,
                "user.registered",
                "user",
                user_id,
                {"role": "student"},
            )
    except sqlite3.IntegrityError as error:
        if "users.email" in str(error).lower() or "unique" in str(error).lower():
            raise ValueError("An account with that email already exists.") from error
        raise
    return connection.execute(
        "SELECT id, email, display_name, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def authenticate_user(connection, email, password):
    try:
        normalized_email = normalize_email(email)
    except ValueError:
        normalized_email = ""
    row = connection.execute(
        """
        SELECT id, email, display_name, role, password_salt, password_hash, suspended_at
        FROM users WHERE email = ?
        """,
        (normalized_email,),
    ).fetchone()
    if not row:
        verify_password(password if isinstance(password, str) else "", _DUMMY_SALT, _DUMMY_HASH)
        return None
    if row["suspended_at"] is not None or not verify_password(
        password, row["password_salt"], row["password_hash"]
    ):
        return None
    return row


def bootstrap_admin(connection, email, password):
    normalized_email = normalize_email(email)
    salt, password_hash = hash_password(password)
    now = utc_now()
    with immediate_transaction(connection):
        existing = connection.execute(
            "SELECT id, role FROM users WHERE email = ?", (normalized_email,)
        ).fetchone()
        if existing:
            connection.execute(
                """
                UPDATE users
                SET role = 'admin', password_salt = ?, password_hash = ?
                WHERE id = ?
                """,
                (salt, password_hash, existing["id"]),
            )
            connection.execute(
                "DELETE FROM auth_sessions WHERE user_id = ?", (existing["id"],)
            )
            user_id = existing["id"]
        else:
            user_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO users
                    (id, email, display_name, password_salt, password_hash, role, created_at)
                VALUES (?, ?, ?, ?, ?, 'admin', ?)
                """,
                (user_id, normalized_email, normalized_email.split("@")[0], salt, password_hash, now),
            )
            connection.execute(
                """
                INSERT INTO subscriptions (id, user_id, status, updated_at)
                VALUES (?, ?, 'free', ?)
                """,
                (str(uuid.uuid4()), user_id, now),
            )
        write_audit(
            connection,
            user_id,
            "admin.bootstrapped",
            "user",
            user_id,
            {},
        )
    return user_id
