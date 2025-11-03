"""Service A: first internal hop after the edge."""

from __future__ import annotations

from common.issuer_client import IssuerClient, TokenResponse

from .context import ServiceContext
from .util import build_external_token


def process_request(ctx: "ServiceContext", inbound: TokenResponse) -> TokenResponse:
    """Validate inbound token and mint a new RCT for Service B."""

    claims = ctx.validator("svc.a").validate(inbound.access_token).claims
    actor = claims.get("act", {})
    print(
        f"[svc.a] inbound rid={claims.get('rid')} tenant={actor.get('tenant_id')} user={actor.get('user_id')}"
    )

    rct2 = ctx.issuer.exchange_token(
        workload_id=ctx.workload_id,
        subject_token_type="jwt",
        subject_token=inbound.access_token,
        audience="svc.b",
        scopes=claims.get("scp", []),
        purpose=claims.get("pur"),
        resource=claims.get("rsrc"),
    )

    print("[svc.a] exchanged RCT-2 for audience svc.b")
    return rct2


def main() -> None:
    issuer = IssuerClient("http://localhost:8080")
    ctx = ServiceContext(issuer, "svc.a")
    external = build_external_token(
        tenant_id="tenant_demo",
        user_id="user_alpha",
        scopes=["invoice.read"],
        purpose="demo_first_hop",
    )
    rct1 = issuer.exchange_token(
        workload_id="svc.api-gw",
        subject_token_type="external",
        subject_token=external,
        audience="svc.a",
        scopes=["invoice.read"],
        purpose="demo_first_hop",
    )
    process_request(ctx, rct1)


if __name__ == "__main__":
    main()
