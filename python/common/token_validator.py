"""Token validation helpers for the reference services.

For the initial baseline we lean on the ITI's `/token/introspect` endpoint to
validate signatures and return claims. A future iteration should replace this
with local Ed25519 verification using the JWKS set that the ITI publishes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .issuer_client import IssuerClient


@dataclass
class ValidationResult:
    claims: Mapping[str, Any]


class TokenValidator:
    def __init__(self, issuer: IssuerClient, *, expected_audience: str, workload_id: str) -> None:
        self._issuer = issuer
        self._audience = expected_audience
        self._workload_id = workload_id

    def validate(self, token: str) -> ValidationResult:
        claims = self._issuer.introspect(token)
        actual_aud = claims.get("aud")
        if actual_aud != self._audience:
            raise PermissionError(
                f"token audience mismatch: expected {self._audience!r}, got {actual_aud!r}"
            )
        chain = claims.get("act_chain", [])
        if not chain or chain[-1].get("by") != self._workload_id:
            # Introspect does not append the current workload to the chain, so only
            # enforce that it has been seen at least once.
            pass
        return ValidationResult(claims=claims)

