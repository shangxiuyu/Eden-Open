"""
Unified Cloud Gateway and Infrastructure Configuration for Eden/Ahub.
Centralizes cloud gateway URLs, environment variable resolution, and path normalization.
"""

import os

DEFAULT_CLOUD_GATEWAY_URL = "http://47.93.187.177:3405"


def get_cloud_gateway_url(include_v1: bool = False) -> str:
    """
    Resolves the Eden Cloud Gateway URL in priority order across known legacy environment variables:
    1. EDEN_CLOUD_HUB_URL
    2. EDEN_CLOUD_GATEWAY_URL
    3. EDEN_CLOUD_URL
    4. EDEN_GATEWAY_URL
    5. AHUB_GATEWAY_URL
    6. DEFAULT_CLOUD_GATEWAY_URL
    """
    raw = (
        os.environ.get("EDEN_CLOUD_HUB_URL")
        or os.environ.get("EDEN_CLOUD_GATEWAY_URL")
        or os.environ.get("EDEN_CLOUD_URL")
        or os.environ.get("EDEN_GATEWAY_URL")
        or os.environ.get("AHUB_GATEWAY_URL")
        or DEFAULT_CLOUD_GATEWAY_URL
    ).strip().rstrip("/")

    if raw.endswith("/v1"):
        raw = raw[:-3].rstrip("/")

    if include_v1:
        return f"{raw}/v1"
    return raw


def is_user_message(msg: dict, user_id: str | None = None) -> bool:
    """Check whether a message dict represents a message sent by a human user."""
    if not isinstance(msg, dict):
        return False
    if msg.get("isUser") is True:
        return True
    if msg.get("sender") == "user":
        return True
    sender_id = msg.get("senderId") or msg.get("sender_id")
    if sender_id and (sender_id == "WebUser" or (user_id and sender_id == user_id)):
        return True
    return False

