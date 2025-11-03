"""Service C: final async consumer demonstrating downstream access."""

from __future__ import annotations

from common.issuer_client import IssuerClient, TokenResponse

from .context import ServiceContext
from .util import build_external_token


def process_request(ctx: "ServiceContext", inbound: TokenResponse) -> None:
    claims = ctx.validator("svc.c").validate(inbound.access_token).claims
    print("[svc.c] async job authorized; actor chain:")
    for hop in claims.get("act_chain", []):
        print(f"    - {hop.get('at')} by {hop.get('by')}")


def main() -> None:
    issuer = IssuerClient("http://localhost:8080")

    from . import service_a, service_b, worker

    external = build_external_token(
        tenant_id="tenant_demo",
        user_id="user_delta",
        scopes=["invoice.read"],
        purpose="demo_async_consumer",
    )
    rct1 = issuer.exchange_token(
        workload_id="svc.api-gw",
        subject_token_type="external",
        subject_token=external,
        audience="svc.a",
        scopes=["invoice.read"],
        purpose="demo_async_consumer",
    )
    ctx_a = ServiceContext(issuer, "svc.a")
    rct2 = service_a.process_request(ctx_a, rct1)
    ctx_b = ServiceContext(issuer, "svc.b")
    wt, _ = service_b.process_request(ctx_b, rct2)
    ctx_worker = ServiceContext(issuer, "svc.worker")
    rct3 = worker.resume_job(ctx_worker, wt)

    ctx_c = ServiceContext(issuer, "svc.c")
    process_request(ctx_c, rct3)


if __name__ == "__main__":
    main()
