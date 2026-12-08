"""Authenticated web-AI policy, separate from free public source search."""

import hashlib
import hmac
import json

from app import civic_ai, civic_usage, security


def peer_bucket(request):
    """Use the trusted ASGI peer, never a browser-selected forwarded header."""
    peer = request.client.host if request.client else "unknown"
    return hashlib.sha256(peer.encode()).hexdigest()


def allowance(request, user=None):
    """Only the current account's allowance and generic service state are public."""
    result = {
        "state": "unavailable",
        "remaining_requests": None,
        "remaining_tokens": None,
        "reset_at": None,
        "retry_after_seconds": None,
    }
    user = user or security.authenticate(request)
    if user is None:
        return {**result, "state": "login_required"}
    if (
        not request.app.state.civic_allow_ai
        or not civic_ai.configuration_status()["configured"]
    ):
        return result
    saved = civic_usage.allowance(
        request.app.state.civic_database,
        account_id=user["id"],
        client_id=peer_bucket(request),
        is_admin=user["role"] == "admin",
    )
    reason = saved.get("reason")
    state = (
        "available"
        if saved["available"]
        else (
            "busy"
            if reason == "busy"
            else (
                "unavailable"
                if reason in {"unavailable", "circuit_open", "pilot_limit"}
                else "limited"
            )
        )
    )
    return {
        "state": state,
        "remaining_requests": saved["requests_remaining"],
        "remaining_tokens": saved["tokens_remaining"],
        "reset_at": saved["reset_at"],
        "retry_after_seconds": saved.get("retry_after_seconds") or None,
    }


def operation(request, user, token, *, purpose, values):
    """Bind a private opaque nonce to this account and HMAC-protected input digest."""
    fingerprint = hmac.new(
        request.app.state.settings.secret.encode(),
        json.dumps({"purpose": purpose, "values": values}, sort_keys=True).encode(),
        hashlib.sha256,
    ).hexdigest()
    return civic_usage.request_scope(
        request.app.state.civic_database,
        account_id=user["id"],
        client_id=peer_bucket(request),
        is_admin=user["role"] == "admin",
        request_token=str(token),
        purpose=purpose,
        fingerprint=fingerprint,
    )
