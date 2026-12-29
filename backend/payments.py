import hashlib
import hmac
import json
import urllib.error
import urllib.parse
import urllib.request


PAYSTACK_API = "https://api.paystack.co"
PREMIUM_AMOUNT_KOBO = 500_000
PREMIUM_CURRENCY = "NGN"


class PaymentConfigurationError(Exception):
    pass


class PaymentGatewayError(Exception):
    pass


class PaymentValidationError(Exception):
    pass


def _secret_key(config):
    key = config.paystack_secret_key
    expected_prefix = "sk_live_" if config.production else "sk_test_"
    if not key:
        raise PaymentConfigurationError(
            "Paystack is not configured. Set PAYSTACK_SECRET_KEY on the server."
        )
    if not key.startswith(expected_prefix):
        raise PaymentConfigurationError(
            f"{config.app_env} requires a Paystack {expected_prefix[:-1]} secret key."
        )
    return key


def ensure_paystack_configured(config):
    _secret_key(config)


def _request(config, path, body=None, timeout=15):
    key = _secret_key(config)
    encoded = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        PAYSTACK_API + path,
        data=encoded,
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="GET" if body is None else "POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response_body = response.read(1_000_001)
            if len(response_body) > 1_000_000:
                raise PaymentGatewayError("Paystack response exceeded the size limit.")
            payload = json.loads(response_body.decode("utf-8"))
    except PaymentConfigurationError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PaymentGatewayError("Paystack could not be reached. Try again shortly.") from error
    if not isinstance(payload, dict) or payload.get("status") is not True:
        raise PaymentGatewayError("Paystack did not accept the request.")
    return payload.get("data")


def initialize_transaction(config, payment, user, callback_url):
    return _request(
        config,
        "/transaction/initialize",
        {
            "email": user["email"],
            "amount": PREMIUM_AMOUNT_KOBO,
            "currency": PREMIUM_CURRENCY,
            "reference": payment["reference"],
            "callback_url": callback_url,
            "metadata": {
                "payment_id": payment["id"],
                "user_id": payment["user_id"],
                "product": "PRIME SCHOLARS PREMIUM",
            },
        },
    )


def verify_transaction(config, reference):
    encoded_reference = urllib.parse.quote(reference, safe="")
    return _request(config, "/transaction/verify/" + encoded_reference)


def validate_successful_transaction(transaction, payment, user):
    if not isinstance(transaction, dict):
        raise PaymentValidationError("Paystack returned an invalid transaction.")
    if transaction.get("status") != "success":
        raise PaymentValidationError("Paystack has not confirmed a successful payment.")
    if transaction.get("currency") != PREMIUM_CURRENCY:
        raise PaymentValidationError("Payment currency does not match NGN.")
    amount = transaction.get("amount")
    if type(amount) is not int or amount != PREMIUM_AMOUNT_KOBO:
        raise PaymentValidationError("Payment amount does not match the premium price.")
    if transaction.get("reference") != payment["reference"]:
        raise PaymentValidationError("Payment reference does not match the pending payment.")

    customer = transaction.get("customer")
    metadata = transaction.get("metadata")
    if not isinstance(customer, dict) or not isinstance(metadata, dict):
        raise PaymentValidationError("Paystack transaction is missing ownership metadata.")
    if str(customer.get("email", "")).casefold() != user["email"].casefold():
        raise PaymentValidationError("Payment customer does not match the student.")
    if metadata.get("payment_id") != payment["id"]:
        raise PaymentValidationError("Payment record does not match the verified transaction.")
    if metadata.get("user_id") != payment["user_id"]:
        raise PaymentValidationError("Payment owner does not match the verified transaction.")

    transaction_id = transaction.get("id")
    if type(transaction_id) is not int or transaction_id < 1:
        raise PaymentValidationError("Paystack transaction ID is invalid.")
    return transaction_id


def verify_webhook_signature(secret_key, raw_body, supplied_signature):
    if not secret_key or not supplied_signature:
        return False
    expected = hmac.new(
        secret_key.encode("utf-8"), raw_body, hashlib.sha512
    ).hexdigest()
    return hmac.compare_digest(expected, supplied_signature.strip().lower())


def webhook_event_hash(raw_body):
    return hashlib.sha256(raw_body).hexdigest()
