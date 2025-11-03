"""Service B: synchronous handoff and async job producer."""

from __future__ import annotations

import uuid
from typing import Mapping, Tuple

from common.issuer_client import IssuerClient, TokenResponse

from .context import ServiceContext
from .util import build_external_token

def process_request(ctx: "ServiceContext", inbound: TokenResponse) -> Tuple[TokenResponse, Mapping[str, object]]:
    claims = ctx.validator("svc.b").validate(inbound.access_token).claims
    print(f"[svc.b] sync processing for resource={claims.get('rsrc')} scopes={claims.get('scp')}")

    job = {"id": f"job-{uuid.uuid4().hex[:6]}", "type": "invoice-index"}
    wt = ctx.issuer.mint_work_token(
        workload_id=ctx.workload_id,
        subject_token=inbound.access_token,
        audience="svc.worker",
        scopes=claims.get("scp", []),
        job=job,
        payload_hash="sha256-demo",
        purpose=claims.get("pur"),
    )

    print(f"[svc.b] minted work token for {job['id']}")
    return wt, claims


def main() -> None:
    issuer = IssuerClient("http://localhost:8080")
    ctx_a = ServiceContext(issuer, "svc.a")
    from . import service_a  # local import to reuse process without cycles

    external = build_external_token(
        tenant_id="tenant_demo",
        user_id="user_beta",
        scopes=["invoice.read"],
        purpose="demo_sync_handoff",
    )
    rct1 = issuer.exchange_token(
        workload_id="svc.api-gw",
        subject_token_type="external",
        subject_token=external,
        audience="svc.a",
        scopes=["invoice.read"],
        purpose="demo_sync_handoff",
    )
    rct2 = service_a.process_request(ctx_a, rct1)

    ctx_b = ServiceContext(issuer, "svc.b")
    process_request(ctx_b, rct2)


if __name__ == "__main__":
    main()
