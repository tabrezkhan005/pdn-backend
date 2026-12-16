import hashlib
import hmac
import uuid

import razorpay
from django.conf import settings

_fake_gateway_singleton = None


class PaymentGateway:
    def create_order(self, amount_paise, receipt_ref, notes=None):
        raise NotImplementedError

    def verify_webhook_signature(self, body_bytes, signature):
        raise NotImplementedError

    def verify_checkout_signature(self, order_id, payment_id, signature):
        raise NotImplementedError

    def fetch_payment(self, payment_id):
        raise NotImplementedError

    def refund_payment(self, payment_id, amount_paise=None):
        raise NotImplementedError

    def list_captured_payments(self, from_ts, to_ts):
        """Return list of captured payment dicts between unix timestamps."""
        raise NotImplementedError


class RazorpayGateway(PaymentGateway):
    def __init__(self):
        self.client = razorpay.Client(
            auth=(
                settings.RAZORPAY_KEY_ID,
                settings.RAZORPAY_KEY_SECRET,
            )
        )
        self.webhook_secret = settings.RAZORPAY_WEBHOOK_SECRET

    def create_order(self, amount_paise, receipt_ref, notes=None):
        data = {
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt_ref,
            "notes": notes or {},
        }
        order = self.client.order.create(data=data)
        return order["id"]

    def verify_webhook_signature(self, body_bytes, signature):
        try:
            self.client.utility.verify_webhook_signature(
                body_bytes.decode("utf-8") if isinstance(body_bytes, bytes) else body_bytes,
                signature,
                self.webhook_secret,
            )
            return True
        except razorpay.errors.SignatureVerificationError:
            return False
        except Exception:
            expected_sig = hmac.new(
                self.webhook_secret.encode("utf-8"),
                body_bytes if isinstance(body_bytes, bytes) else body_bytes.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            return hmac.compare_digest(expected_sig, signature or "")

    def verify_checkout_signature(self, order_id, payment_id, signature):
        try:
            self.client.utility.verify_payment_signature(
                {
                    "razorpay_order_id": order_id,
                    "razorpay_payment_id": payment_id,
                    "razorpay_signature": signature,
                }
            )
            return True
        except razorpay.errors.SignatureVerificationError:
            return False
        except Exception:
            msg = f"{order_id}|{payment_id}"
            expected_sig = hmac.new(
                settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
                msg.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            return hmac.compare_digest(expected_sig, signature or "")

    def fetch_payment(self, payment_id):
        return self.client.payment.fetch(payment_id)

    def refund_payment(self, payment_id, amount_paise=None):
        data = {}
        if amount_paise:
            data["amount"] = amount_paise
        return self.client.payment.refund(payment_id, data)

    def list_captured_payments(self, from_ts, to_ts):
        # Razorpay pagination; collect first page for daily recon (extend later if needed).
        result = self.client.payment.all({"from": int(from_ts), "to": int(to_ts), "count": 100})
        items = result.get("items", []) if isinstance(result, dict) else []
        return [p for p in items if p.get("status") == "captured"]


class FakeGateway(PaymentGateway):
    def __init__(self):
        self.orders = {}
        self.payments = {}
        self.refunds = {}

    def create_order(self, amount_paise, receipt_ref, notes=None):
        order_id = f"order_fake_{uuid.uuid4().hex}"
        self.orders[order_id] = {
            "amount": amount_paise,
            "receipt": receipt_ref,
            "notes": notes or {},
        }
        return order_id

    def verify_webhook_signature(self, body_bytes, signature):
        return signature == "fake_valid_signature"

    def verify_checkout_signature(self, order_id, payment_id, signature):
        return signature == "fake_valid_signature"

    def fetch_payment(self, payment_id):
        return self.payments.get(
            payment_id,
            {"id": payment_id, "status": "captured", "amount": 0, "order_id": None},
        )

    def refund_payment(self, payment_id, amount_paise=None):
        refund_id = f"rfnd_{uuid.uuid4().hex[:12]}"
        self.refunds[refund_id] = {
            "id": refund_id,
            "payment_id": payment_id,
            "amount": amount_paise,
            "status": "processed",
        }
        return self.refunds[refund_id]

    def list_captured_payments(self, from_ts, to_ts):
        out = []
        for pid, p in self.payments.items():
            if p.get("status") != "captured":
                continue
            created = p.get("created_at", 0)
            if from_ts <= created <= to_ts:
                out.append({"id": pid, **p})
        return out

    def register_captured(self, payment_id, order_id, amount_paise, created_at):
        self.payments[payment_id] = {
            "id": payment_id,
            "order_id": order_id,
            "amount": amount_paise,
            "status": "captured",
            "method": "upi",
            "created_at": created_at,
        }


def reset_fake_gateway():
    global _fake_gateway_singleton
    _fake_gateway_singleton = None


def get_gateway():
    global _fake_gateway_singleton
    if settings.USE_FAKE_PAYMENT_GATEWAY:
        if _fake_gateway_singleton is None:
            _fake_gateway_singleton = FakeGateway()
        return _fake_gateway_singleton
    return RazorpayGateway()
