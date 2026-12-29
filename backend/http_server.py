import json
import logging
import mimetypes
import os
import re
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import ai_service, auth_service, knowledge
from .config import PROJECT_ROOT
from .database import connection_scope, immediate_transaction, utc_now, write_audit
from .document_extractor import ExtractionError, extract_document_text
from .payments import (
    PaymentConfigurationError,
    PaymentGatewayError,
    PaymentValidationError,
)
from .payment_service import (
    PaymentNotFoundError,
    expire_records,
    initialize_premium_payment,
    process_webhook,
    verify_user_payment,
)
from .security import (
    AuthenticationError,
    AuthorizationError,
    RateLimitError,
    SESSION_COOKIE,
    check_csrf,
    create_session,
    enforce_rate_limit,
    get_cookie_token,
    load_session,
    new_id,
    normalize_email,
    opaque_subject,
    revoke_session,
)


LOGGER = logging.getLogger("scholarsync")
MAX_JSON_BODY = 1_000_000
MAX_UPLOAD_BODY = 15_000_000
API_PATH = "/api/"
ADMIN_USER_PATH = re.compile(r"^/api/admin/users/([0-9a-f-]{36})/suspend$")


class ScholarSyncHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, config, catalog_sources):
        self.config = config
        self.catalog_sources = catalog_sources
        super().__init__(address, handler)


class ScholarSyncHandler(BaseHTTPRequestHandler):
    server_version = "ScholarSync"
    sys_version = ""

    def log_message(self, format_string, *args):
        return

    @property
    def config(self):
        return self.server.config

    def _security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'self'; object-src 'none'; "
            "frame-ancestors 'none'; frame-src 'none'; "
            "form-action 'self' https://checkout.paystack.com; "
            "script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'",
        )
        if self.config.production:
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    def _send_json(self, status, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self._security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        for name, value in extra_headers or []:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_cookie_response(self, payload, raw_token, max_age):
        cookie = (
            f"{SESSION_COOKIE}={raw_token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}"
        )
        if self.config.secure_cookies:
            cookie += "; Secure"
        self._send_json(200, payload, [("Set-Cookie", cookie)])

    def _clear_session_cookie(self):
        cookie = f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        if self.config.secure_cookies:
            cookie += "; Secure"
        return [("Set-Cookie", cookie)]

    def _read_body(self, limit=MAX_JSON_BODY):
        content_length = self.headers.get("Content-Length")
        if not content_length:
            raise ValueError("Request body is required.")
        try:
            length = int(content_length)
        except ValueError as error:
            raise ValueError("Content-Length is invalid.") from error
        if length < 1 or length > limit:
            raise ValueError("Request body is empty or exceeds the size limit.")
        return self.rfile.read(length)

    def _read_json(self, limit=MAX_JSON_BODY):
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ValueError("Content-Type must be application/json.")
        raw_body = self._read_body(limit)
        try:
            value = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Request body must contain valid UTF-8 JSON.") from error
        if not isinstance(value, dict):
            raise ValueError("Request body must be a JSON object.")
        return value

    def _validate_origin(self, required=True):
        origin = self.headers.get("Origin")
        fetch_site = self.headers.get("Sec-Fetch-Site", "").lower()
        if fetch_site == "cross-site":
            raise AuthorizationError("Cross-site requests are not allowed.")
        if not origin:
            if required:
                raise AuthorizationError("A same-origin request is required.")
            return
        parsed = urlsplit(origin)
        if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != self.headers.get(
            "Host", ""
        ).lower():
            raise AuthorizationError("Cross-origin requests are not allowed.")
        if self.config.production and parsed.scheme != "https":
            raise AuthorizationError("HTTPS is required.")

    def _session(self, connection, required=True):
        raw_token = get_cookie_token(self.headers.get("Cookie"))
        session = load_session(connection, raw_token)
        if required and not session:
            raise AuthenticationError("Sign in to continue.")
        return session, raw_token

    def _require_write_session(self, connection, admin=False):
        self._validate_origin()
        session, raw_token = self._session(connection)
        check_csrf(session, self.headers.get("X-CSRF-Token"))
        if admin and session["role"] != "admin":
            raise AuthorizationError("Administrator access is required.")
        return session, raw_token

    def _rate_limit(self, connection, bucket, limit, window_seconds):
        address = self.client_address[0] if self.client_address else "unknown"
        enforce_rate_limit(connection, bucket, opaque_subject(address), limit, window_seconds)

    def _public_account(self, connection, user):
        subscription = connection.execute(
            """
            SELECT status, activated_at, expires_at
            FROM subscriptions WHERE user_id = ?
            """,
            (user["user_id"] if "user_id" in user.keys() else user["id"],),
        ).fetchone()
        usage = ai_service.usage_status(
            connection,
            user["user_id"] if "user_id" in user.keys() else user["id"],
            self.config,
        )
        return {
            "id": user["user_id"] if "user_id" in user.keys() else user["id"],
            "email": user["email"],
            "displayName": user["display_name"],
            "role": user["role"],
            "membership": {
                "status": subscription["status"] if subscription else "free",
                "activatedAt": subscription["activated_at"] if subscription else None,
                "expiresAt": subscription["expires_at"] if subscription else None,
            },
            "aiUsage": usage,
        }

    def _api_error(self, error):
        if isinstance(error, AuthenticationError):
            status = 401
        elif isinstance(error, AuthorizationError):
            status = 403
        elif isinstance(error, RateLimitError):
            self._send_json(
                429,
                {"error": str(error), "retryAfter": error.retry_after},
                [("Retry-After", str(error.retry_after))],
            )
            return
        elif isinstance(error, ai_service.QuotaExceededError):
            status = 429
            self._send_json(
                status,
                {"error": str(error), "limit": error.limit, "used": error.used},
            )
            return
        elif isinstance(error, PaymentNotFoundError):
            status = 404
        elif isinstance(error, PaymentConfigurationError):
            status = 503
        elif isinstance(error, PaymentGatewayError):
            status = 502
        elif isinstance(error, PaymentValidationError):
            status = 409
        elif isinstance(error, ai_service.AIConfigurationError):
            status = 503
        elif isinstance(error, ai_service.AIProviderError):
            status = 502
        elif isinstance(error, ExtractionError):
            status = 400
        elif isinstance(error, PermissionError):
            status = 403
        elif isinstance(error, ValueError):
            status = 400
        else:
            LOGGER.error("Unhandled request error: %s", type(error).__name__)
            status = 500
            error = RuntimeError("The request could not be completed.")
        self._send_json(status, {"error": str(error)})

    def _serve_static(self, request_path):
        decoded_path = unquote(request_path)
        if decoded_path == "/":
            relative = "index.html"
        elif decoded_path == "/premium.html":
            relative = "premium.html"
        elif decoded_path == "/admin.html":
            relative = "admin.html"
        elif decoded_path.startswith("/src/"):
            relative = decoded_path.lstrip("/")
            if Path(relative).suffix.lower() not in (".js", ".css"):
                self._send_json(404, {"error": "Not found."})
                return
        elif decoded_path == "/public/data/catalog.json":
            relative = decoded_path.lstrip("/")
        else:
            self._send_json(404, {"error": "Not found."})
            return
        candidate = (PROJECT_ROOT / relative).resolve()
        if PROJECT_ROOT not in candidate.parents or not candidate.is_file():
            self._send_json(404, {"error": "Not found."})
            return
        content = candidate.read_bytes()
        content_type = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        if candidate.suffix.lower() == ".js":
            content_type = "text/javascript"
        self.send_response(200)
        self._security_headers()
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        route = urlsplit(self.path)
        if not route.path.startswith(API_PATH):
            self._serve_static(route.path)
            return
        try:
            with connection_scope(self.config.database_path) as connection:
                self._route_get(connection, route.path, parse_qs(route.query))
        except Exception as error:
            self._api_error(error)

    def _route_get(self, connection, path, query):
        if path == "/api/me":
            expire_records(connection)
            session, _ = self._session(connection, required=False)
            if not session:
                self._send_json(200, {"authenticated": False})
                return
            payload = self._public_account(connection, session)
            payload["authenticated"] = True
            payload["csrfToken"] = session["csrf_token"]
            self._send_json(200, payload)
            return

        if path == "/api/status":
            self._send_json(
                200,
                {
                    "productName": "PRIME SCHOLARS PREMIUM",
                    "priceNaira": 5000,
                    "currency": "NGN",
                    "durationMonths": 3,
                    "paymentType": "one_time",
                    "aiConfigured": bool(self.config.ai_api_key),
                    "paystackConfigured": bool(self.config.paystack_secret_key),
                },
            )
            return

        if path == "/api/ai/conversations":
            session, _ = self._session(connection)
            self._send_json(
                200, {"conversations": ai_service.list_conversations(connection, session["user_id"])}
            )
            return

        if path == "/api/payments/history":
            session, _ = self._session(connection)
            expire_records(connection)
            rows = connection.execute(
                """
                SELECT id, reference, amount_kobo, currency, status, created_at, expires_at,
                       successful_at, activated_at, subscription_expires_at, failure_reason
                FROM payments WHERE user_id = ? ORDER BY created_at DESC LIMIT 100
                """,
                (session["user_id"],),
            ).fetchall()
            self._send_json(
                200,
                {
                    "payments": [
                        {
                            "id": row["id"],
                            "reference": row["reference"],
                            "amountKobo": row["amount_kobo"],
                            "currency": row["currency"],
                            "status": row["status"],
                            "createdAt": row["created_at"],
                            "expiresAt": row["expires_at"],
                            "successfulAt": row["successful_at"],
                            "activatedAt": row["activated_at"],
                            "subscriptionExpiresAt": row["subscription_expires_at"],
                            "failureReason": row["failure_reason"],
                        }
                        for row in rows
                    ]
                },
            )
            return

        if path == "/api/premium/resources":
            session, _ = self._session(connection)
            expire_records(connection)
            subscription = connection.execute(
                "SELECT status, expires_at FROM subscriptions WHERE user_id = ?",
                (session["user_id"],),
            ).fetchone()
            if (
                not subscription
                or subscription["status"] != "active"
                or subscription["expires_at"] <= utc_now()
            ):
                raise AuthorizationError("An active premium subscription is required.")
            resources = knowledge.get_premium_resources_for_student(connection)
            self._send_json(
                200,
                {
                    "resources": [
                        {
                            "id": row["id"],
                            "title": row["title"],
                            "course": row["course_name"],
                            "content": row["content"],
                            "createdAt": row["created_at"],
                        }
                        for row in resources
                    ]
                },
            )
            return

        if path.startswith("/api/admin/"):
            session, _ = self._session(connection)
            if session["role"] != "admin":
                raise AuthorizationError("Administrator access is required.")
            expire_records(connection)
            if path == "/api/admin/summary":
                self._admin_summary(connection)
            elif path == "/api/admin/subscriptions":
                self._admin_subscriptions(connection, query)
            elif path == "/api/admin/payments":
                self._admin_payments(connection)
            elif path == "/api/admin/events":
                self._admin_events(connection)
            elif path == "/api/admin/knowledge":
                self._admin_knowledge(connection)
            elif path == "/api/admin/premium-resources":
                resources = knowledge.list_premium_resources(connection)
                self._send_json(
                    200,
                    {
                        "resources": [
                            {
                                "id": row["id"],
                                "title": row["title"],
                                "course": row["course_name"],
                                "createdAt": row["created_at"],
                            }
                            for row in resources
                        ]
                    },
                )
            elif path == "/api/admin/audit":
                self._admin_audit(connection)
            else:
                self._send_json(404, {"error": "Not found."})
            return

        self._send_json(404, {"error": "Not found."})

    def _admin_summary(self, connection):
        total_students = connection.execute(
            "SELECT COUNT(*) AS count FROM users WHERE role = 'student'"
        ).fetchone()["count"]
        active = connection.execute(
            "SELECT COUNT(*) AS count FROM subscriptions WHERE status = 'active'"
        ).fetchone()["count"]
        expired = connection.execute(
            "SELECT COUNT(*) AS count FROM subscriptions WHERE status = 'expired'"
        ).fetchone()["count"]
        successful = connection.execute(
            "SELECT COUNT(*) AS count FROM payments WHERE status = 'successful'"
        ).fetchone()["count"]
        failed = connection.execute(
            "SELECT COUNT(*) AS count FROM payments WHERE status = 'failed'"
        ).fetchone()["count"]
        revenue = connection.execute(
            "SELECT COALESCE(SUM(amount_kobo), 0) AS total FROM payments WHERE status = 'successful'"
        ).fetchone()["total"]
        self._send_json(
            200,
            {
                "totalFreeStudents": max(0, total_students - active),
                "totalPremiumStudents": active,
                "activeSubscriptions": active,
                "expiredSubscriptions": expired,
                "successfulTransactions": successful,
                "failedTransactions": failed,
                "verifiedRevenueKobo": revenue,
                "verifiedRevenueNaira": revenue / 100,
                "currency": "NGN",
            },
        )

    def _admin_subscriptions(self, connection, query):
        search = (query.get("q") or [""])[0].strip()[:100]
        pattern = "%" + search.replace("%", "\\%").replace("_", "\\_") + "%"
        rows = connection.execute(
            """
            SELECT u.id, u.email, u.display_name, u.suspended_at, u.created_at,
                   s.status, s.activated_at, s.expires_at, p.reference AS last_reference
            FROM users AS u
            LEFT JOIN subscriptions AS s ON s.user_id = u.id
            LEFT JOIN payments AS p ON p.id = s.last_payment_id
            WHERE u.role = 'student'
              AND (? = '' OR u.email LIKE ? ESCAPE '\\' OR u.display_name LIKE ? ESCAPE '\\')
            ORDER BY u.created_at DESC LIMIT 100
            """,
            (search, pattern, pattern),
        ).fetchall()
        self._send_json(
            200,
            {
                "subscriptions": [
                    {
                        "userId": row["id"],
                        "email": row["email"],
                        "displayName": row["display_name"],
                        "status": row["status"] or "free",
                        "suspended": row["suspended_at"] is not None,
                        "createdAt": row["created_at"],
                        "activatedAt": row["activated_at"],
                        "expiresAt": row["expires_at"],
                        "lastPaymentReference": row["last_reference"],
                    }
                    for row in rows
                ]
            },
        )

    def _admin_payments(self, connection):
        rows = connection.execute(
            """
            SELECT p.id, p.user_id, u.email, p.reference, p.amount_kobo, p.currency,
                   p.status, p.created_at, p.successful_at, p.activated_at,
                   p.subscription_expires_at, p.failure_reason
            FROM payments AS p JOIN users AS u ON u.id = p.user_id
            ORDER BY p.created_at DESC LIMIT 100
            """
        ).fetchall()
        self._send_json(
            200,
            {
                "payments": [
                    {
                        "id": row["id"],
                        "userId": row["user_id"],
                        "email": row["email"],
                        "reference": row["reference"],
                        "amountKobo": row["amount_kobo"],
                        "currency": row["currency"],
                        "status": row["status"],
                        "createdAt": row["created_at"],
                        "successfulAt": row["successful_at"],
                        "activatedAt": row["activated_at"],
                        "subscriptionExpiresAt": row["subscription_expires_at"],
                        "failureReason": row["failure_reason"],
                    }
                    for row in rows
                ]
            },
        )

    def _admin_events(self, connection):
        rows = connection.execute(
            """
            SELECT id, event_type, reference, payment_id, processing_status,
                   result_code, received_at, processed_at
            FROM payment_events ORDER BY received_at DESC LIMIT 100
            """
        ).fetchall()
        self._send_json(
            200,
            {
                "events": [
                    {
                        "id": row["id"],
                        "type": row["event_type"],
                        "reference": row["reference"],
                        "paymentId": row["payment_id"],
                        "status": row["processing_status"],
                        "result": row["result_code"],
                        "receivedAt": row["received_at"],
                        "processedAt": row["processed_at"],
                    }
                    for row in rows
                ]
            },
        )

    def _admin_knowledge(self, connection):
        rows = connection.execute(
            """
            SELECT source_id, source_title, source_url, course_name, access_tier,
                   COUNT(*) AS chunk_count,
                   MAX(created_at) AS indexed_at
            FROM academic_chunks
            GROUP BY source_id, source_title, source_url, course_name, access_tier
            ORDER BY source_title COLLATE NOCASE LIMIT 500
            """
        ).fetchall()
        self._send_json(
            200,
            {
                "sources": [
                    {
                        "sourceId": row["source_id"],
                        "title": row["source_title"],
                        "url": row["source_url"],
                        "course": row["course_name"],
                        "accessTier": row["access_tier"],
                        "chunks": row["chunk_count"],
                        "indexedAt": row["indexed_at"],
                    }
                    for row in rows
                ]
            },
        )

    def _admin_audit(self, connection):
        rows = connection.execute(
            """
            SELECT a.id, a.actor_id, u.email AS actor_email, a.action, a.entity_type,
                   a.entity_id, a.details_json, a.created_at
            FROM audit_logs AS a LEFT JOIN users AS u ON u.id = a.actor_id
            ORDER BY a.created_at DESC LIMIT 100
            """
        ).fetchall()
        self._send_json(
            200,
            {
                "auditLogs": [
                    {
                        "id": row["id"],
                        "actorId": row["actor_id"],
                        "actorEmail": row["actor_email"],
                        "action": row["action"],
                        "entityType": row["entity_type"],
                        "entityId": row["entity_id"],
                        "details": json.loads(row["details_json"]),
                        "createdAt": row["created_at"],
                    }
                    for row in rows
                ]
            },
        )

    def do_POST(self):
        route = urlsplit(self.path)
        try:
            if route.path == "/api/paystack/webhook":
                self._handle_webhook()
                return
            if route.path == "/api/admin/knowledge/upload":
                self._handle_knowledge_upload()
                return
            body = self._read_json(250_000 if route.path == "/api/admin/knowledge" else MAX_JSON_BODY)
            with connection_scope(self.config.database_path) as connection:
                self._route_post(connection, route.path, body)
        except Exception as error:
            self._api_error(error)

    def _route_post(self, connection, path, body):
        if path in ("/api/auth/register", "/api/auth/login"):
            self._validate_origin()
            self._rate_limit(
                connection,
                "auth-register" if path.endswith("register") else "auth-login",
                5 if path.endswith("register") else 20,
                3600 if path.endswith("register") else 600,
            )
            if path.endswith("register"):
                user = auth_service.register_user(
                    connection,
                    body.get("email"),
                    body.get("password"),
                    body.get("displayName"),
                )
            else:
                user = auth_service.authenticate_user(
                    connection, body.get("email"), body.get("password")
                )
                if not user:
                    raise AuthenticationError("Email or password is incorrect.")
            raw_token, csrf_token, expires = create_session(
                connection, user["id"], self.config.session_days
            )
            session = {
                "id": user["id"],
                "email": user["email"],
                "display_name": user["display_name"],
                "role": user["role"],
            }
            payload = self._public_account(connection, session)
            payload["authenticated"] = True
            payload["csrfToken"] = csrf_token
            max_age = max(1, int((expires - datetime.now(timezone.utc)).total_seconds()))
            self._send_cookie_response(payload, raw_token, max_age)
            return

        if path == "/api/auth/logout":
            session, raw_token = self._require_write_session(connection)
            revoke_session(connection, raw_token)
            self._send_json(200, {"ok": True}, self._clear_session_cookie())
            return

        if path == "/api/ai/ask":
            session, _ = self._require_write_session(connection)
            expire_records(connection)
            self._rate_limit(connection, "ai-user-" + session["user_id"], 60, 3600)
            result = ai_service.answer_question(
                connection,
                self.config,
                session["user_id"],
                body.get("question"),
                body.get("conversationId"),
            )
            self._send_json(200, result)
            return

        if path == "/api/payments/initialize":
            session, _ = self._require_write_session(connection)
            expire_records(connection)
            self._rate_limit(connection, "payments-user-" + session["user_id"], 5, 3600)
            user = connection.execute(
                "SELECT id, email FROM users WHERE id = ?", (session["user_id"],)
            ).fetchone()
            result = initialize_premium_payment(connection, self.config, user)
            self._send_json(200, result)
            return

        if path == "/api/payments/verify":
            session, _ = self._require_write_session(connection)
            expire_records(connection)
            result = verify_user_payment(
                connection,
                self.config,
                session,
                body.get("reference"),
            )
            membership = connection.execute(
                "SELECT status, expires_at FROM subscriptions WHERE user_id = ?",
                (session["user_id"],),
            ).fetchone()
            self._send_json(
                200,
                {
                    "status": result["status"],
                    "reference": result["reference"],
                    "membership": dict(membership) if membership else {"status": "free"},
                },
            )
            return

        match = ADMIN_USER_PATH.fullmatch(path)
        if match:
            session, _ = self._require_write_session(connection, admin=True)
            target_id = match.group(1)
            if target_id == session["user_id"]:
                raise ValueError("Administrators cannot suspend their own account.")
            suspended = body.get("suspended")
            if not isinstance(suspended, bool):
                raise ValueError("suspended must be true or false.")
            target = connection.execute(
                "SELECT id FROM users WHERE id = ? AND role = 'student'", (target_id,)
            ).fetchone()
            if not target:
                raise ValueError("Student account was not found.")
            timestamp = utc_now() if suspended else None
            with immediate_transaction(connection):
                connection.execute(
                    "UPDATE users SET suspended_at = ? WHERE id = ?",
                    (timestamp, target_id),
                )
                if suspended:
                    connection.execute(
                        "DELETE FROM auth_sessions WHERE user_id = ?", (target_id,)
                    )
                write_audit(
                    connection,
                    session["user_id"],
                    "user.suspended" if suspended else "user.unsuspended",
                    "user",
                    target_id,
                    {},
                )
            self._send_json(200, {"userId": target_id, "suspended": suspended})
            return

        if path == "/api/admin/knowledge":
            session, _ = self._require_write_session(connection, admin=True)
            self._rate_limit(connection, "admin-import-" + session["user_id"], 20, 3600)
            source_id = body.get("sourceId")
            source = self.server.catalog_sources.get(source_id)
            if not source:
                raise ValueError("Choose a verified course-material or past-question source.")
            result = knowledge.index_verified_source(
                connection, session["user_id"], source, body.get("content")
            )
            self._send_json(201, {"sourceId": source_id, **result})
            return

        if path == "/api/admin/premium-resources":
            session, _ = self._require_write_session(connection, admin=True)
            self._rate_limit(connection, "admin-resource-" + session["user_id"], 20, 3600)
            result = knowledge.create_premium_resource(
                connection,
                session["user_id"],
                body.get("title"),
                body.get("course"),
                body.get("content"),
            )
            self._send_json(201, result)
            return

        self._send_json(404, {"error": "Not found."})

    def _handle_webhook(self):
        try:
            raw_body = self._read_body(250_000)
            signature = self.headers.get("x-paystack-signature", "")
            with connection_scope(self.config.database_path) as connection:
                self._rate_limit(connection, "paystack-webhook", 300, 60)
                result = process_webhook(
                    connection, self.config, raw_body, signature
                )
            self._send_json(200, result)
        except PaymentValidationError as error:
            self._send_json(401, {"error": str(error)})
        except (PaymentConfigurationError, PaymentGatewayError) as error:
            self._send_json(503, {"error": str(error)})
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
        except Exception as error:
            LOGGER.error("Webhook processing failed: %s", type(error).__name__)
            self._send_json(500, {"error": "Webhook processing failed; Paystack may retry."})

    def _handle_knowledge_upload(self):
        try:
            content_type = self.headers.get("Content-Type", "")
            if not content_type.lower().startswith("multipart/form-data;"):
                raise ValueError("Content-Type must be multipart/form-data.")
            with connection_scope(self.config.database_path) as connection:
                session, _ = self._require_write_session(connection, admin=True)
                self._rate_limit(connection, "admin-import-" + session["user_id"], 20, 3600)
                raw_body = self._read_body(MAX_UPLOAD_BODY)
                header = (
                    "Content-Type: "
                    + content_type
                    + "\r\nMIME-Version: 1.0\r\n\r\n"
                ).encode("utf-8")
                multipart = BytesParser(policy=policy.default).parsebytes(header + raw_body)
                if not multipart.is_multipart():
                    raise ValueError("Upload body is not a valid multipart form.")
                fields = {}
                parts = list(multipart.iter_parts())
                if len(parts) > 10:
                    raise ValueError("Upload contains too many form fields.")
                for part in parts:
                    field_name = part.get_param("name", header="content-disposition")
                    if field_name not in ("sourceId", "file"):
                        continue
                    payload = part.get_payload(decode=True) or b""
                    if field_name == "sourceId":
                        try:
                            fields["sourceId"] = payload.decode("utf-8").strip()
                        except UnicodeDecodeError as error:
                            raise ValueError("Source ID must be UTF-8.") from error
                    else:
                        fields["filename"] = Path(part.get_filename() or "").name
                        fields["file"] = payload
                source_id = fields.get("sourceId")
                source = self.server.catalog_sources.get(source_id)
                if not source:
                    raise ValueError("Choose a verified course-material or past-question source.")
                filename = fields.get("filename", "")
                if not filename or len(filename) > 255:
                    raise ValueError("Choose a valid source file.")
                content = extract_document_text(filename, fields.get("file", b""))
                result = knowledge.index_verified_source(
                    connection, session["user_id"], source, content
                )
                self._send_json(
                    201,
                    {
                        "sourceId": source_id,
                        "filename": filename,
                        **result,
                    },
                )
        except Exception as error:
            self._api_error(error)

    def do_DELETE(self):
        route = urlsplit(self.path)
        if route.path.startswith("/api/"):
            try:
                with connection_scope(self.config.database_path) as connection:
                    session, _ = self._require_write_session(connection, admin=True)
                    self._rate_limit(connection, "admin-delete-" + session["user_id"], 30, 60)
                    self._send_json(404, {"error": "Not found."})
            except Exception as error:
                self._api_error(error)
            return
        self._send_json(404, {"error": "Not found."})

    def do_OPTIONS(self):
        self._send_json(405, {"error": "Method not allowed."})


def create_server(host, port, config, catalog):
    return ScholarSyncHTTPServer(
        (host, port),
        ScholarSyncHandler,
        config,
        knowledge.build_catalog_source_map(catalog),
    )
