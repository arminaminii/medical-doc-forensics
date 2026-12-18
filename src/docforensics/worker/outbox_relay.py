"""Transactional Outbox Relay & HMAC-SHA256 Signed Webhook Delivery."""

from __future__ import annotations

import hashlib
import hmac
import json
import urllib.request
from typing import Any, Callable, Dict, List, Optional


USER_AGENT = "DocForensics-Webhook/1.0"


def sign_webhook_payload(payload_bytes: bytes, secret: str) -> str:
    """Compute hex HMAC-SHA256 signature header value (`sha256=<hex>`)."""
    mac = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def verify_webhook_signature(payload_bytes: bytes, secret: str, header_value: str) -> bool:
    """Constant-time verification of an incoming `X-DocForensics-Signature` header."""
    expected = sign_webhook_payload(payload_bytes, secret)
    return hmac.compare_digest(expected, header_value.strip())


def deliver_webhook(
    url: str,
    payload: Dict[str, Any],
    *,
    secret: str = "",
    timeout_sec: float = 5.0,
    sender: Optional[Callable[[str, bytes, Dict[str, str], float], int]] = None,
) -> tuple[bool, int]:
    """POST JSON payload to webhook URL with optional HMAC-SHA256 signature."""
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    if secret:
        headers["X-DocForensics-Signature"] = sign_webhook_payload(body, secret)

    if sender is not None:
        code = sender(url, body, headers, timeout_sec)
        return (200 <= code < 300), code

    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            code = int(getattr(resp, "status", 200))
            return (200 <= code < 300), code
    except Exception:
        return False, 0


class OutboxRelay:
    """Polls undispatched outbox events and delivers them reliably (at-least-once)."""

    def __init__(
        self,
        db: Any,
        *,
        webhook_secret: str = "",
        dispatch_fn: Optional[Callable[[Dict[str, Any]], bool]] = None,
        webhook_sender: Optional[Callable[[str, bytes, Dict[str, str], float], int]] = None,
    ) -> None:
        self.db = db
        self.webhook_secret = webhook_secret
        self.dispatch_fn = dispatch_fn
        self.webhook_sender = webhook_sender

    def poll_once(self, limit: int = 50) -> Dict[str, int]:
        """Process up to `limit` pending outbox events and mark delivered ones dispatched."""
        pending: List[Dict[str, Any]] = self.db.list_pending_outbox(limit=limit)
        dispatched = 0
        failed = 0
        for row in pending:
            event_id = row["id"]
            event_type = row["event_type"]
            raw_payload = row["payload_json"]
            payload = json.loads(raw_payload) if isinstance(raw_payload, str) else dict(raw_payload)

            ok = False
            if event_type == "job.completed.webhook" and payload.get("webhook_url"):
                ok, _ = deliver_webhook(
                    payload["webhook_url"],
                    payload.get("body", payload),
                    secret=self.webhook_secret,
                    sender=self.webhook_sender,
                )
            elif self.dispatch_fn is not None:
                ok = bool(self.dispatch_fn({"event_type": event_type, **payload}))
            else:
                ok = True

            if ok:
                self.db.mark_outbox_dispatched(event_id)
                dispatched += 1
            else:
                failed += 1
        return {"polled": len(pending), "dispatched": dispatched, "failed": failed}
