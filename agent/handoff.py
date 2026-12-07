"""Handing a conversation to a human: builds the handoff record. A ticketing integration would send it onward."""

import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger("agent.handoff")

PRIORITY = {
    "scam_in_progress": "urgent",
    "credentials_shared": "urgent",
    "fraud_suspected": "high",
    "verification_locked": "high",
    "large_dispute": "high",
    "legal_complaint": "high",
    "upset_customer": "normal",
    "human_request": "normal",
}


def create(reason, state):
    verified = state.get("verified") or {}
    record = {
        "reason": reason,
        "priority": PRIORITY.get(reason, "normal"),
        "customer_id": verified.get("customer_id"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "last_user_message": "[redacted]" if state.get("redact") else state.get("user_message", ""),
        "recent_messages": list(state.get("messages") or [])[-6:],  # already redacted where needed
    }
    logger.info("handoff %s", json.dumps(record))
    return record
