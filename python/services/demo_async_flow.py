"""Async hand-off demo focusing on Work Token mint + resume."""

from __future__ import annotations

import uuid

from common.issuer_client import IssuerClient

from .context import ServiceContext
from .util import build_external_token


def main() -> None:
    issuer = IssuerClient("http://localhost:8080")

    ext = build_external_token(
        tenant_id="tenant_async",
        user_id="user_async",
        scopes=["report.generate"],
        purpose="batch_report",
    )

    rct_edge = issuer.exchange_token(
        workload_id="svc.api-gw",
        subject_token_type="external",
        subject_token=ext,
        audience="svc.scheduler",
        scopes=["report.generate"],
        purpose="batch_report",
    )

    scheduler_ctx = ServiceContext(issuer, "svc.scheduler")
    scheduler_ctx.validator("svc.scheduler").validate(rct_edge.access_token)

    wt = issuer.mint_work_token(
        workload_id=scheduler_ctx.workload_id,
        subject_token=rct_edge.access_token,
        audience="svc.worker",
        scopes=["report.generate"],
        job={"id": str(uuid.uuid4()), "type": "batch-report"},
        purpose="batch_report",
    )
    print(f"Minted WT exp={wt.expires_in}s for async job")

    worker_ctx = ServiceContext(issuer, "svc.worker")
    worker_ctx.validator("svc.worker").validate(wt.access_token)

    rct_worker = issuer.exchange_token(
        workload_id=worker_ctx.workload_id,
        subject_token_type="jwt",
        subject_token=wt.access_token,
        audience="svc.storage",
        scopes=["report.generate"],
        purpose="batch_report",
    )

    storage_ctx = ServiceContext(issuer, "svc.storage")
    storage_ctx.validator("svc.storage").validate(rct_worker.access_token)

    print("Async hand-off validated successfully.")


if __name__ == "__main__":
    main()
