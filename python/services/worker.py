"""Worker service that resumes async jobs."""

from __future__ import annotations

from common.issuer_client import IssuerClient, TokenResponse

from .context import ServiceContext
from .util import build_external_token


def resume_job(ctx: "ServiceContext", wt: TokenResponse) -> TokenResponse:
    claims = ctx.validator("svc.worker").validate(wt.access_token).claims
    print(f"[svc.worker] resuming job {claims.get('job', {}).get('id')}")

    rct = ctx.issuer.exchange_token(
        workload_id=ctx.workload_id,
        subject_token_type="jwt",
        subject_token=wt.access_token,
        audience="svc.c",
        scopes=claims.get("scp", []),
        purpose=claims.get("pur"),
    )

    print("[svc.worker] exchanged WT for RCT-3 (aud=svc.c)")
    return rct


def main() -> None:
    issuer = IssuerClient("http://localhost:8080")

    from . import service_a, service_b

    external = build_external_token(
        tenant_id="tenant_demo",
        user_id="user_gamma",
        scopes=["invoice.read"],
        purpose="demo_async_worker",
    )
    rct1 = issuer.exchange_token(
        workload_id="svc.api-gw",
        subject_token_type="external",
        subject_token=external,
        audience="svc.a",
        scopes=["invoice.read"],
        purpose="demo_async_worker",
    )
    ctx_a = ServiceContext(issuer, "svc.a")
    rct2 = service_a.process_request(ctx_a, rct1)

    ctx_b = ServiceContext(issuer, "svc.b")
    wt, _ = service_b.process_request(ctx_b, rct2)

    ctx_worker = ServiceContext(issuer, "svc.worker")
    resume_job(ctx_worker, wt)


if __name__ == "__main__":
    main()
