import json
import uuid
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from .database import immediate_transaction, utc_now, write_audit
from .payments import (
    PaymentConfigurationError,
    PaymentGatewayError,
    PaymentValidationError,
    ensure_paystack_configured,
    initialize_transaction,
    validate_successful_transaction,
    verify_transaction,
    verify_webhook_signature,
    webhook_event_hash,
)


class PaymentNotFoundError(Exception):
    pass


def _add_calendar_months(value, months):
    year = value.year + (value.month - 1 + months) // 12
    month = (value.month - 1 + months) % 12 + 1
    day = min(value.day, monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def _iso_utc(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def expire_records(connection):
    now = utc_now()
    with immediate_transaction(connection):
        subscriptions = connection.execute(
            """
            SELECT user_id FROM subscriptions
            WHERE status = 'active' AND expires_at <= ?
            """,
            (now,),
        ).fetchall()
        connection.execute(
            """
            UPDATE subscriptions SET status = 'expired', updated_at = ?
            WHERE status = 'active' AND expires_at <= ?
            """,
            (now, now),
        )
        for row in subscriptions:
            write_audit(
                connection,
                None,
                "subscription.expired",
                "subscription",
                row["user_id"],
                {"reason": "scheduled_expiry"},
            )
        pending = connection.execute(
            """
            SELECT id FROM payments WHERE status = 'pending' AND expires_at <= ?
            """,
            (now,),
        ).fetchall()
        connection.execute(
            "UPDATE payments SET status = 'expired' WHERE status = 'pending' AND expires_at <= ?",
            (now,),
        )
        for row in pending:
            write_audit(
                connection,
                None,
                "payment.expired",
                "payment",
                row["id"],
                {"reason": "checkout_window_elapsed"},
            )


def initialize_premium_payment(connection, config, user):
    ensure_paystack_configured(config)
    now = datetime.now(timezone.utc)
    payment_id = str(uuid.uuid4())
    reference = "PRIME-" + uuid.uuid4().hex.upper()
    expires_at = _iso_utc(now + timedelta(minutes=config.payment_pending_minutes))
    with immediate_transaction(connection):
        connection.execute(
            """
            INSERT INTO payments
                (id, user_id, reference, amount_kobo, currency, status, created_at, expires_at)
            VALUES (?, ?, ?, 500000, 'NGN', 'pending', ?, ?)
            """,
            (payment_id, user["id"], reference, _iso_utc(now), expires_at),
        )
        write_audit(
            connection,
            user["id"],
            "payment.initialized",
            "payment",
            payment_id,
            {"reference": reference, "amount_kobo": 500000, "currency": "NGN"},
        )

    payment = connection.execute(
        "SELECT * FROM payments WHERE id = ?", (payment_id,)
    ).fetchone()
    callback_url = config.site_url + "/premium.html?payment=callback"
    try:
        result = initialize_transaction(config, payment, user, callback_url)
        authorization_url = result.get("authorization_url") if isinstance(result, dict) else None
        parsed_url = urlparse(authorization_url) if isinstance(authorization_url, str) else urlparse("")
        if (
            parsed_url.scheme != "https"
            or parsed_url.hostname != "checkout.paystack.com"
        ):
            raise PaymentGatewayError("Paystack returned an invalid checkout URL.")
        return {
            "paymentId": payment_id,
            "reference": reference,
            "authorizationUrl": authorization_url,
            "expiresAt": expires_at,
        }
    except (PaymentConfigurationError, PaymentGatewayError) as error:
        with immediate_transaction(connection):
            connection.execute(
                "UPDATE payments SET status = 'failed', failure_reason = ? WHERE id = ? AND status = 'pending'",
                (str(error)[:250], payment_id),
            )
            write_audit(
                connection,
                user["id"],
                "payment.initialization_failed",
                "payment",
                payment_id,
                {"reason": str(error)[:160]},
            )
        raise


def _mark_payment_failed(connection, payment_id, reason):
    with immediate_transaction(connection):
        connection.execute(
            """
            UPDATE payments SET status = 'failed', failure_reason = ?
            WHERE id = ? AND status IN ('pending', 'expired')
            """,
            (reason[:250], payment_id),
        )
        write_audit(
            connection,
            None,
            "payment.verification_failed",
            "payment",
            payment_id,
            {"reason": reason[:160]},
        )


def _activate_verified_payment(connection, payment, user, transaction):
    transaction_id = validate_successful_transaction(transaction, payment, user)
    now = datetime.now(timezone.utc)
    now_iso = _iso_utc(now)
    with immediate_transaction(connection):
        current = connection.execute(
            "SELECT * FROM payments WHERE id = ?", (payment["id"],)
        ).fetchone()
        if current["status"] == "successful":
            if current["gateway_transaction_id"] != str(transaction_id):
                raise PaymentValidationError(
                    "Payment reference was already processed with a different transaction."
                )
            return connection.execute(
                "SELECT * FROM subscriptions WHERE user_id = ?", (user["id"],)
            ).fetchone()

        current_user = connection.execute(
            "SELECT id, email, suspended_at FROM users WHERE id = ?", (user["id"],)
        ).fetchone()
        if not current_user or current_user["suspended_at"] is not None:
            raise PaymentValidationError("The student account is not eligible for activation.")
        subscription = connection.execute(
            "SELECT * FROM subscriptions WHERE user_id = ?", (user["id"],)
        ).fetchone()
        active_renewal = (
            subscription
            and subscription["status"] == "active"
            and subscription["expires_at"] > now_iso
        )
        if active_renewal:
            expires = datetime.fromisoformat(subscription["expires_at"])
            activated_at = subscription["activated_at"]
        else:
            expires = now
            activated_at = now_iso
        new_expiry = _iso_utc(_add_calendar_months(expires, 3))

        connection.execute(
            """
            UPDATE payments
            SET status = 'successful', successful_at = ?, gateway_transaction_id = ?,
                failure_reason = NULL, activated_at = ?, subscription_expires_at = ?
            WHERE id = ?
            """,
            (now_iso, str(transaction_id), now_iso, new_expiry, payment["id"]),
        )
        connection.execute(
            """
            INSERT INTO subscriptions
                (id, user_id, status, activated_at, expires_at, last_payment_id, updated_at)
            VALUES (?, ?, 'active', ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                status = 'active',
                activated_at = excluded.activated_at,
                expires_at = excluded.expires_at,
                last_payment_id = excluded.last_payment_id,
                updated_at = excluded.updated_at
            """,
            (
                str(uuid.uuid4()),
                user["id"],
                activated_at,
                new_expiry,
                payment["id"],
                now_iso,
            ),
        )
        write_audit(
            connection,
            user["id"],
            "subscription.activated",
            "subscription",
            user["id"],
            {
                "payment_id": payment["id"],
                "reference": payment["reference"],
                "expires_at": new_expiry,
            },
        )
        return connection.execute(
            "SELECT * FROM subscriptions WHERE user_id = ?", (user["id"],)
        ).fetchone()


def verify_user_payment(connection, config, user, reference):
    if not isinstance(reference, str) or not 1 <= len(reference) <= 100:
        raise PaymentNotFoundError("Payment reference was not found.")
    payment = connection.execute(
        "SELECT * FROM payments WHERE reference = ? AND user_id = ?",
        (reference, user["id"]),
    ).fetchone()
    if not payment:
        raise PaymentNotFoundError("Payment reference was not found.")
    if payment["status"] == "successful":
        return payment
    transaction = verify_transaction(config, reference)
    if isinstance(transaction, dict) and transaction.get("status") == "success":
        _activate_verified_payment(connection, payment, user, transaction)
    elif isinstance(transaction, dict) and transaction.get("status") in (
        "failed",
        "abandoned",
        "reversed",
    ):
        _mark_payment_failed(connection, payment["id"], "Paystack status: " + transaction["status"])
    return connection.execute(
        "SELECT * FROM payments WHERE id = ?", (payment["id"],)
    ).fetchone()


def process_webhook(connection, config, raw_body, supplied_signature):
    if not verify_webhook_signature(
        config.paystack_secret_key, raw_body, supplied_signature
    ):
        raise PaymentValidationError("Paystack webhook signature is invalid.")
    try:
        event = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PaymentValidationError("Paystack webhook body is invalid JSON.") from error
    if not isinstance(event, dict) or not isinstance(event.get("event"), str):
        raise PaymentValidationError("Paystack webhook event is invalid.")
    event_type = event["event"][:100]
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    reference = data.get("reference")
    if not isinstance(reference, str):
        reference = None
    digest = webhook_event_hash(raw_body)
    event_id = str(uuid.uuid4())

    with immediate_transaction(connection):
        existing = connection.execute(
            "SELECT * FROM payment_events WHERE event_hash = ?", (digest,)
        ).fetchone()
        if existing and existing["processing_status"] == "processed":
            return {"duplicate": True, "status": "processed"}
        if not existing:
            connection.execute(
                """
                INSERT INTO payment_events
                    (id, event_hash, event_type, reference, processing_status, received_at)
                VALUES (?, ?, ?, ?, 'received', ?)
                """,
                (event_id, digest, event_type, reference, utc_now()),
            )
        else:
            event_id = existing["id"]

    if event_type != "charge.success" or not reference:
        with immediate_transaction(connection):
            connection.execute(
                """
                UPDATE payment_events SET processing_status = 'ignored',
                    result_code = ?, processed_at = ? WHERE id = ?
                """,
                ("unsupported_event", utc_now(), event_id),
            )
        return {"duplicate": False, "status": "ignored"}

    payment = connection.execute(
        """
        SELECT p.*, u.email, u.display_name, u.role, u.suspended_at
        FROM payments AS p JOIN users AS u ON u.id = p.user_id
        WHERE p.reference = ?
        """,
        (reference,),
    ).fetchone()
    if not payment:
        with immediate_transaction(connection):
            connection.execute(
                """
                UPDATE payment_events SET processing_status = 'ignored',
                    result_code = ?, processed_at = ? WHERE id = ?
                """,
                ("unknown_reference", utc_now(), event_id),
            )
        return {"duplicate": False, "status": "ignored"}

    with immediate_transaction(connection):
        connection.execute(
            "UPDATE payment_events SET payment_id = ? WHERE id = ?",
            (payment["id"], event_id),
        )

    try:
        verified = verify_transaction(config, reference)
        if not isinstance(verified, dict) or verified.get("status") != "success":
            raise PaymentValidationError("Paystack verification did not confirm success.")
        student = {
            "id": payment["user_id"],
            "email": payment["email"],
        }
        _activate_verified_payment(connection, payment, student, verified)
    except (PaymentConfigurationError, PaymentGatewayError, PaymentValidationError) as error:
        with immediate_transaction(connection):
            connection.execute(
                """
                UPDATE payment_events SET processing_status = 'failed',
                    result_code = ?, processed_at = ? WHERE id = ?
                """,
                (str(error)[:160], utc_now(), event_id),
            )
        raise

    with immediate_transaction(connection):
        connection.execute(
            """
            UPDATE payment_events SET processing_status = 'processed',
                result_code = 'verified_and_activated', processed_at = ? WHERE id = ?
            """,
            (utc_now(), event_id),
        )
    return {"duplicate": False, "status": "processed"}
