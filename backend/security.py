import hashlib
import hmac
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie

from .database import immediate_transaction, utc_now


PASSWORD_ITERATIONS = 310_000
SESSION_COOKIE = "scholarsync_session"


class AuthenticationError(Exception):
    pass


class AuthorizationError(Exception):
    pass


class RateLimitError(Exception):
    def __init__(self, retry_after):
        super().__init__("Too many requests. Please try again later.")
        self.retry_after = retry_after


def normalize_email(value):
    if not isinstance(value, str):
        raise ValueError("Enter a valid email address.")
    email = value.strip().casefold()
    if len(email) > 254 or email.count("@") != 1:
        raise ValueError("Enter a valid email address.")
    local, domain = email.split("@")
    if not local or not domain or "." not in domain:
        raise ValueError("Enter a valid email address.")
    if any(character.isspace() for character in email):
        raise ValueError("Enter a valid email address.")
    return email


def validate_password(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 128:
        raise ValueError("Password must be between 12 and 128 characters.")
    if password.strip() != password:
        raise ValueError("Password cannot start or end with whitespace.")


def hash_password(password, salt=None):
    validate_password(password)
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS, dklen=32
    )
    return salt, digest


def verify_password(password, salt, expected_hash):
    if not isinstance(password, str) or len(password) > 128:
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS, dklen=32
    )
    return hmac.compare_digest(candidate, expected_hash)


def create_session(connection, user_id, session_days):
    raw_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=session_days)
    connection.execute(
        """
        INSERT INTO auth_sessions (token_hash, user_id, csrf_token, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            hashlib.sha256(raw_token.encode("ascii")).hexdigest(),
            user_id,
            csrf_token,
            now.isoformat(timespec="seconds"),
            expires.isoformat(timespec="seconds"),
        ),
    )
    return raw_token, csrf_token, expires


def get_cookie_token(cookie_header):
    if not cookie_header:
        return None
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header)
    except Exception:
        return None
    morsel = cookie.get(SESSION_COOKIE)
    return morsel.value if morsel else None


def load_session(connection, raw_token):
    if not raw_token:
        return None
    token_hash = hashlib.sha256(raw_token.encode("ascii", errors="ignore")).hexdigest()
    row = connection.execute(
        """
        SELECT s.user_id, s.csrf_token, s.expires_at, u.email, u.display_name,
               u.role, u.suspended_at
        FROM auth_sessions AS s
        JOIN users AS u ON u.id = s.user_id
        WHERE s.token_hash = ?
        """,
        (token_hash,),
    ).fetchone()
    if not row:
        return None
    if row["expires_at"] <= utc_now() or row["suspended_at"] is not None:
        connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))
        return None
    return row


def revoke_session(connection, raw_token):
    if raw_token:
        token_hash = hashlib.sha256(raw_token.encode("ascii", errors="ignore")).hexdigest()
        connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))


def check_csrf(session, supplied_token):
    if not session or not isinstance(supplied_token, str):
        raise AuthorizationError("Your session has expired. Sign in again.")
    if not hmac.compare_digest(session["csrf_token"], supplied_token):
        raise AuthorizationError("Request verification failed. Refresh and try again.")


def enforce_rate_limit(connection, bucket, subject, limit, window_seconds):
    now = int(time.time())
    window_start = now - (now % window_seconds)
    with immediate_transaction(connection):
        row = connection.execute(
            "SELECT window_start, request_count FROM rate_limits WHERE bucket = ? AND subject = ?",
            (bucket, subject),
        ).fetchone()
        if not row or row["window_start"] != window_start:
            connection.execute(
                """
                INSERT INTO rate_limits (bucket, subject, window_start, request_count)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(bucket, subject) DO UPDATE SET
                    window_start = excluded.window_start,
                    request_count = 1
                """,
                (bucket, subject, window_start),
            )
            return
        if row["request_count"] >= limit:
            raise RateLimitError(max(1, row["window_start"] + window_seconds - now))
        connection.execute(
            "UPDATE rate_limits SET request_count = request_count + 1 WHERE bucket = ? AND subject = ?",
            (bucket, subject),
        )


def opaque_subject(value):
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()


def new_id():
    return str(uuid.uuid4())
