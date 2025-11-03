"""Utility helpers shared across the reference service demos."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def build_external_token(
    *, tenant_id: str, user_id: str, scopes: list[str], purpose: str, client_id: str = "public-web"
) -> str:
    payload: dict[str, Any] = {
        "act": {"tenant_id": tenant_id, "user_id": user_id, "client_id": client_id},
        "rid": str(uuid.uuid4()),
        "tid": str(uuid.uuid4()),
        "scp": scopes,
        "pur": purpose,
    }
    return b64url(json.dumps(payload).encode("utf-8"))

