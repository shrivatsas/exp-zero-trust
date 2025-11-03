"""Lightweight client for the Go-based Internal Token Issuer (ITI).

This module intentionally sticks to the Python standard library so it can run
in constrained environments. It exposes helper methods for the reference flow
scripts to exchange and mint tokens as well as to introspect them (the latter
is a temporary stand-in until per-service signature verification is wired in).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, MutableMapping, Optional


@dataclass
class TokenResponse:
    """Represents a response from the ITI token endpoints."""

    access_token: str
    issued_token_type: str
    token_type: str
    expires_in: int
    kid: str


class IssuerClient:
    """Minimal HTTP client for the reference ITI implementation."""

    def __init__(self, base_url: str) -> None:
        self._base = base_url.rstrip("/")

    def exchange_token(
        self,
        *,
        workload_id: str,
        subject_token_type: str,
        subject_token: str,
        audience: str,
        scopes: Optional[Iterable[str]] = None,
        purpose: str | None = None,
        resource: Optional[Mapping[str, Any]] = None,
        requested_lifetime_seconds: int | None = None,
    ) -> TokenResponse:
        payload: MutableMapping[str, Any] = {
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token_type": subject_token_type,
            "subject_token": subject_token,
            "requested_token_type": "jwt",
            "audience": audience,
        }
        if scopes:
            payload["scope"] = " ".join(scopes)
        if purpose:
            payload["purpose"] = purpose
        if resource:
            payload["resource"] = resource
        if requested_lifetime_seconds:
            payload["requested_token_lifetime"] = requested_lifetime_seconds

        data = self._post_json("/token/exchange", payload, workload_id)
        return TokenResponse(
            access_token=data["access_token"],
            issued_token_type=data.get("issued_token_type", "jwt"),
            token_type=data.get("token_type", "Bearer"),
            expires_in=int(data.get("expires_in", 0)),
            kid=data.get("kid", ""),
        )

    def mint_work_token(
        self,
        *,
        workload_id: str,
        subject_token: str,
        subject_token_type: str = "jwt",
        audience: str,
        scopes: Iterable[str],
        job: Mapping[str, Any],
        payload_hash: str | None = None,
        purpose: str | None = None,
        requested_lifetime_seconds: int | None = None,
    ) -> TokenResponse:
        payload: MutableMapping[str, Any] = {
            "subject_token_type": subject_token_type,
            "subject_token": subject_token,
            "audience": audience,
            "scopes": list(scopes),
            "job": job,
        }
        if payload_hash:
            payload["payload_sha256"] = payload_hash
        if purpose:
            payload["purpose"] = purpose
        if requested_lifetime_seconds:
            payload["requested_token_lifetime"] = requested_lifetime_seconds

        data = self._post_json("/token/mint", payload, workload_id)
        return TokenResponse(
            access_token=data["access_token"],
            issued_token_type=data.get("issued_token_type", "jwt"),
            token_type=data.get("token_type", "Bearer"),
            expires_in=int(data.get("expires_in", 0)),
            kid=data.get("kid", ""),
        )

    def introspect(self, token: str) -> Mapping[str, Any]:
        data = self._post_json("/token/introspect", {"token": token}, workload_id=None)
        if not data.get("active"):
            raise ValueError("inactive token")
        return data["claims"]

    def fetch_jwks(self) -> Mapping[str, Any]:
        return self._get_json("/.well-known/jwks.json")

    # --- internal helpers -------------------------------------------------

    def _post_json(self, path: str, payload: Mapping[str, Any], workload_id: str | None) -> Mapping[str, Any]:
        url = f"{self._base}{path}"
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=body, method="POST")
        request.add_header("Content-Type", "application/json")
        if workload_id:
            request.add_header("X-Workload-Id", workload_id)
        return self._execute(request)

    def _get_json(self, path: str) -> Mapping[str, Any]:
        url = f"{self._base}{path}"
        request = urllib.request.Request(url, method="GET")
        return self._execute(request)

    def _execute(self, request: urllib.request.Request) -> Mapping[str, Any]:
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                payload = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:  # pragma: no cover - simple wrapper
            detail = exc.read().decode("utf-8")
            raise RuntimeError(f"{exc.code} {exc.reason}: {detail}") from None
        except urllib.error.URLError as exc:  # pragma: no cover - simple wrapper
            raise RuntimeError(f"failed to reach ITI: {exc.reason}") from exc
        return json.loads(payload)

