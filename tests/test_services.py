import hashlib
import hmac
import json
import tempfile
import threading
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import HTTPCookieProcessor, Request, build_opener
from http.cookiejar import CookieJar
from unittest.mock import patch

from backend import ai_service, auth_service, payment_service
from backend.config import AppConfig
from backend.database import connection_scope, initialize
from backend.http_server import create_server
from backend.payments import webhook_event_hash
from backend.security import create_session, load_session
from server import load_catalog


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.database_path = str(Path(self.temp_directory.name) / "test.sqlite3")
        self.config = replace(
            AppConfig.from_env(),
            database_path=self.database_path,
            app_env="test",
            site_url="http://127.0.0.1:4173",
            ai_free_daily_limit=1,
            ai_premium_daily_limit=50,
            ai_api_key="test-provider-key",
            paystack_secret_key="sk_test_unit_test_secret",
        )
        initialize(self.database_path)

    def tearDown(self):
        self.temp_directory.cleanup()

    def create_user(self, email="student@example.edu", password="long-password-123"):
        with connection_scope(self.database_path) as connection:
            return auth_service.register_user(
                connection, email, password, "Test Student"
            )

    def create_pending_payment(self, user, suffix=""):
        payment_id = "payment-" + user["id"] + suffix
        reference = "PRIME-" + user["id"].replace("-", "").upper() + suffix.upper()
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        expires_at = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(
            timespec="seconds"
        )
        with connection_scope(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO payments
                    (id, user_id, reference, amount_kobo, currency, status, created_at, expires_at)
                VALUES (?, ?, ?, 500000, 'NGN', 'pending', ?, ?)
                """,
                (payment_id, user["id"], reference, created_at, expires_at),
            )
            payment = connection.execute(
                "SELECT * FROM payments WHERE id = ?", (payment_id,)
            ).fetchone()
        return payment

    def successful_transaction(self, payment, user, transaction_id=12345):
        return {
            "id": transaction_id,
            "status": "success",
            "currency": "NGN",
            "amount": 500000,
            "reference": payment["reference"],
            "customer": {"email": user["email"]},
            "metadata": {"payment_id": payment["id"], "user_id": user["id"]},
        }

    def test_admin_bootstrap_applies_entered_password_to_existing_account(self):
        user = self.create_user()
        replacement_password = "new-admin-password-456"

        with connection_scope(self.database_path) as connection:
            session_token, _, _ = create_session(connection, user["id"], 7)
            auth_service.bootstrap_admin(
                connection, user["email"], replacement_password
            )
            admin = auth_service.authenticate_user(
                connection, user["email"], replacement_password
            )
            old_password = auth_service.authenticate_user(
                connection, user["email"], "long-password-123"
            )
            previous_session = load_session(connection, session_token)

        self.assertEqual(admin["role"], "admin")
        self.assertIsNone(old_password)
        self.assertIsNone(previous_session)

    def test_ai_quota_is_reserved_and_persisted_per_account(self):
        user = self.create_user()
        with patch.object(ai_service, "ask_provider", return_value="A step-by-step answer."):
            with connection_scope(self.database_path) as connection:
                first = ai_service.answer_question(
                    connection, self.config, user["id"], "Explain fractions."
                )
                with self.assertRaises(ai_service.QuotaExceededError):
                    ai_service.answer_question(
                        connection, self.config, user["id"], "Explain decimals."
                    )

        self.assertEqual(first["usage"]["used"], 1)
        self.assertEqual(first["usage"]["remaining"], 0)
        self.assertEqual(first["answer"], "A step-by-step answer.")

    def test_verified_payment_activates_and_extends_membership(self):
        user = self.create_user()
        payment = self.create_pending_payment(user)
        transaction = self.successful_transaction(payment, user)
        with patch.object(payment_service, "verify_transaction", return_value=transaction):
            with connection_scope(self.database_path) as connection:
                first = payment_service.verify_user_payment(
                    connection, self.config, user, payment["reference"]
                )
                first_expiry = connection.execute(
                    "SELECT expires_at FROM subscriptions WHERE user_id = ?",
                    (user["id"],),
                ).fetchone()["expires_at"]

        self.assertEqual(first["status"], "successful")

        renewal = self.create_pending_payment(user, "-renewal")
        renewal_transaction = self.successful_transaction(
            renewal, user, transaction_id=12346
        )
        with patch.object(
            payment_service, "verify_transaction", return_value=renewal_transaction
        ):
            with connection_scope(self.database_path) as connection:
                second = payment_service.verify_user_payment(
                    connection, self.config, user, renewal["reference"]
                )
                second_expiry = connection.execute(
                    "SELECT expires_at FROM subscriptions WHERE user_id = ?",
                    (user["id"],),
                ).fetchone()["expires_at"]

        self.assertEqual(second["status"], "successful")
        self.assertGreater(
            datetime.fromisoformat(second_expiry),
            datetime.fromisoformat(first_expiry),
        )
        self.assertEqual(
            datetime.fromisoformat(second_expiry),
            payment_service._add_calendar_months(
                datetime.fromisoformat(first_expiry), 3
            ),
        )

    def test_signed_webhook_is_idempotent(self):
        user = self.create_user()
        payment = self.create_pending_payment(user)
        transaction = self.successful_transaction(payment, user)
        raw_body = json.dumps(
            {"event": "charge.success", "data": {"reference": payment["reference"]}}
        ).encode("utf-8")
        signature = hmac.new(
            self.config.paystack_secret_key.encode("utf-8"),
            raw_body,
            hashlib.sha512,
        ).hexdigest()

        with patch.object(
            payment_service, "verify_transaction", return_value=transaction
        ):
            with connection_scope(self.database_path) as connection:
                first = payment_service.process_webhook(
                    connection, self.config, raw_body, signature
                )
                duplicate = payment_service.process_webhook(
                    connection, self.config, raw_body, signature
                )
                event = connection.execute(
                    "SELECT event_hash, processing_status FROM payment_events"
                ).fetchone()
                subscription = connection.execute(
                    "SELECT status FROM subscriptions WHERE user_id = ?",
                    (user["id"],),
                ).fetchone()

        self.assertEqual(first["status"], "processed")
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(event["event_hash"], webhook_event_hash(raw_body))
        self.assertEqual(event["processing_status"], "processed")
        self.assertEqual(subscription["status"], "active")

    def test_payment_return_url_points_to_premium_workspace(self):
        user = self.create_user()
        with patch.object(
            payment_service,
            "initialize_transaction",
            return_value={"authorization_url": "https://checkout.paystack.com/test"},
        ) as initialize_transaction:
            with connection_scope(self.database_path) as connection:
                result = payment_service.initialize_premium_payment(
                    connection, self.config, user
                )

        self.assertEqual(
            initialize_transaction.call_args.args[3],
            "http://127.0.0.1:4173/premium.html?payment=callback",
        )
        self.assertTrue(result["authorizationUrl"].startswith("https://checkout.paystack.com/"))

    def test_http_registration_creates_a_csrf_protected_session(self):
        server = create_server("127.0.0.1", 0, self.config, load_catalog())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = "http://127.0.0.1:" + str(server.server_address[1])
            opener = build_opener(HTTPCookieProcessor(CookieJar()))
            body = json.dumps(
                {
                    "email": "http-student@example.edu",
                    "password": "http-password-123",
                    "displayName": "HTTP Student",
                }
            ).encode("utf-8")
            registration = Request(
                base_url + "/api/auth/register",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Origin": base_url,
                },
                method="POST",
            )
            with opener.open(registration) as response:
                account = json.loads(response.read().decode("utf-8"))
            self.assertTrue(account["authenticated"])
            self.assertEqual(account["aiUsage"]["limit"], 1)

            with opener.open(base_url + "/api/me") as response:
                current_account = json.loads(response.read().decode("utf-8"))
            self.assertEqual(current_account["id"], account["id"])
            self.assertTrue(current_account["csrfToken"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_http_admin_dashboard_uses_role_protected_backend_apis(self):
        server = create_server("127.0.0.1", 0, self.config, load_catalog())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = "http://127.0.0.1:" + str(server.server_address[1])
            with connection_scope(self.database_path) as connection:
                auth_service.bootstrap_admin(
                    connection,
                    "dashboard-admin@example.edu",
                    "admin-dashboard-password-123",
                )

            opener = build_opener(HTTPCookieProcessor(CookieJar()))
            login_body = json.dumps(
                {
                    "email": "dashboard-admin@example.edu",
                    "password": "admin-dashboard-password-123",
                }
            ).encode("utf-8")
            login = Request(
                base_url + "/api/auth/login",
                data=login_body,
                headers={"Content-Type": "application/json", "Origin": base_url},
                method="POST",
            )
            with opener.open(login) as response:
                account = json.loads(response.read().decode("utf-8"))
            self.assertEqual(account["role"], "admin")

            with opener.open(base_url + "/api/admin/summary") as response:
                summary = json.loads(response.read().decode("utf-8"))
            self.assertIn("verifiedRevenueKobo", summary)
            self.assertIn("activeSubscriptions", summary)

            unauthorized = build_opener()
            denied = Request(base_url + "/api/admin/summary")
            try:
                unauthorized.open(denied)
            except Exception as error:
                self.assertIn("401", str(error))
            else:
                self.fail("Anonymous admin API access unexpectedly succeeded.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
