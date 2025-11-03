"""Synchronous + async flow demo orchestrating three internal services."""

from __future__ import annotations

from common.issuer_client import IssuerClient, TokenResponse

from . import service_a, service_b, service_c, worker
from .context import ServiceContext
from .util import build_external_token


def edge_entrypoint(issuer: IssuerClient) -> TokenResponse:
    print("[edge] validating external token and exchanging for RCT-1")
    external = build_external_token(
        tenant_id="tenant_123",
        user_id="user_789",
        scopes=["invoice.read"],
        purpose="customer_support_view",
    )
    rct1 = issuer.exchange_token(
        workload_id="svc.api-gw",
        subject_token_type="external",
        subject_token=external,
        audience="svc.a",
        scopes=["invoice.read"],
        purpose="customer_support_view",
    )
    print(f"[edge] issued kid={rct1.kid} exp={rct1.expires_in}s")
    return rct1


def main() -> None:
    issuer = IssuerClient("http://localhost:8080")

    rct1 = edge_entrypoint(issuer)

    ctx_a = ServiceContext(issuer, "svc.a")
    rct2 = service_a.process_request(ctx_a, rct1)

    ctx_b = ServiceContext(issuer, "svc.b")
    wt, sync_claims = service_b.process_request(ctx_b, rct2)
    print(f"[demo] sync handoff complete via svc.b (rid={sync_claims['rid']})")

    ctx_worker = ServiceContext(issuer, "svc.worker")
    rct3 = worker.resume_job(ctx_worker, wt)

    ctx_c = ServiceContext(issuer, "svc.c")
    service_c.process_request(ctx_c, rct3)

    print("\nFlow complete. Attribution maintained from edge to final service.")


if __name__ == "__main__":
    main()
