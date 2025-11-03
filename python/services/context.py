"""Shared context structure for reference services."""

from __future__ import annotations

from dataclasses import dataclass

from common.issuer_client import IssuerClient
from common.token_validator import TokenValidator


@dataclass
class ServiceContext:
    issuer: IssuerClient
    workload_id: str

    def validator(self, audience: str) -> TokenValidator:
        return TokenValidator(self.issuer, expected_audience=audience, workload_id=self.workload_id)

