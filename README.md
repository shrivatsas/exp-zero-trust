# Zero‑Trust, End‑to‑End Attribution AuthZ/AuthN for Multi‑Tenant SaaS (Cloud‑Agnostic)

> **Goal**: Preserve attribution to the initial customer request across **sync** and **async** internal hops, while enforcing **zero‑trust** (authenticate+authorize every hop). This design is **cloud‑agnostic** and runnable on bare‑metal, VMs, or Kubernetes. Cloud services are noted only as **alternatives**.

---

## 1) High‑Level Architecture

- **External IdP** (OIDC/OAuth2) — authenticates *customers* only at the **edge** (API Gateway or BFF).
- **Internal Token Issuer (ITI)** — your service that **exchanges** external tokens into short‑lived, audience‑scoped **Request Context Tokens (RCTs)** and **Work Tokens (WTs)** for async jobs.
- **Policy Decision Point (PDP)** — central authorization engine (e.g., **OPA** or **Cedar**) with **local Enforcers** in each service.
- **Workload Identity** — **mTLS** with SPIFFE/SPIRE SVIDs (or X.509 issued by your CA) for service‑to‑service authn to the ITI and peers.
- **Message Bus / Queue** — Kafka/RabbitMQ/Redpanda/NATS. Only **WTs** ride metadata, never raw customer tokens.
- **Datastores** — Postgres/MySQL with **RLS**; ClickHouse with **Row Policies**; object stores with per‑tenant encryption context.
- **Observability** — W3C **Trace Context** (`traceparent`, `tracestate`), and unique **request_id (rid)** for correlation; audit logs record PDP decisions.

### 1.1 Minimal Reference Implementation Blueprint

1. **Edge/API Gateway**: Envoy, Traefik, or Fastify BFF terminates TLS, validates external IdP tokens (via JWKS), performs coarse tenant scoping, and attaches `rid`/`traceparent`.
2. **Internal Token Issuer (ITI)**: lightweight Go/Rust service running behind mTLS. It exchanges external tokens or prior RCTs into new, short‑lived RCTs/WTs signed by keys in Vault Transit/SoftHSM.
3. **Policy Decision**: co-located OPA sidecars (or embedded Cedar policy evaluator) fed by versioned policy bundles. Each workload calls its local PDP before acting on a request.
4. **Service Enforcers**: shared middleware library verifies mTLS peer identity, validates the inbound RCT/WT, calls the PDP, and sets tenant context for the data layer. When calling downstream services it exchanges for a fresh, least-privilege RCT scoped to that hop.
5. **Async Channel**: self-managed Kafka/RabbitMQ/NATS topic with headers for `authorization: Bearer <WT>`, `rid`, `traceparent`, and optional payload digest. Producers mint WTs via the ITI.
6. **Workers**: stateless consumers run the same enforcer middleware, validate WTs, consult the PDP, and exchange for downstream RCTs as needed.
7. **Storage & Audit**: Postgres with RLS and per-request tenant binding, append-only audit logs for PDP decisions, and OpenTelemetry collector + Jaeger/Tempo for traces. All components run on bare metal/VMs/Kubernetes with SPIRE-issued workload certificates.

> Cloud-managed equivalents (e.g., API Gateway + Lambda authorizers, AWS IAM Roles, GCP Workload Identity) can replace the self-managed pieces later; keep the token contracts the same for easy swapping.

### Mermaid: Request Flow (Sync + Async)

```mermaid
sequenceDiagram
    autonumber
    actor U as Customer
    participant G as API Gateway/BFF
    participant ITI as Internal Token Issuer
    participant A as Service A
    participant B as Service B
    participant Q as Queue
    participant W as Worker
    participant C as Service C (downstream)

    U->>G: HTTP + Bearer <External OIDC token>
    G->>G: Validate ext token (IdP JWKS) + coarse authZ
    G->>ITI: mTLS + TokenExchange(ext->RCT-1, aud=svcA, exp=2m)
    ITI-->>G: RCT-1 (JWT/PASETO)
    G->>A: Authorization: Bearer RCT-1 + traceparent + rid
    A->>PDP: Is A allowed (actor=tenant/user, resource, scopes)?
    PDP-->>A: allow + row_filter (if any)
    A->>ITI: Exchange RCT-1 -> RCT-2 (aud=svcB, narrowed scopes)
    ITI-->>A: RCT-2
    A->>B: Authorization: Bearer RCT-2 (propagate traceparent, rid)
    B->>PDP: AuthZ check
    PDP-->>B: allow
    B->>Q: Enqueue job + metadata (WT(job), rid, tid, hash)
    W->>Q: Dequeue job
    Q-->>W: payload + WT(job)
    W->>PDP: AuthZ check (actor, purpose, scopes)
    PDP-->>W: allow
    W->>ITI: Exchange WT(job) -> RCT-3 (aud=svcC, exp=1m)
    ITI-->>W: RCT-3
    W->>C: Authorization: Bearer RCT-3
```

### 1.2 End-to-End Flow Checklist

- **Customer → Edge**: validate external token, derive tenant/user context, start trace, request ITI exchange for `aud=svcA`.
- **Service hops**: every service enforces mTLS, validates inbound RCT, consults PDP, reduces scope, exchanges for a new audience-specific RCT before calling the next hop.
- **Async enqueue**: producer calls ITI to mint a WT bound to the job metadata and pushes it alongside `rid`/`traceparent` headers.
- **Worker resume**: consumer validates WT, checks PDP, optionally exchanges to another RCT for downstream calls, and forwards attribution headers.
- **Data access**: services pass tenant context (`tenant_id`, `rid`) to the database layer (RLS/Row Policies) and persist PDP decision + trace to audit logs.

---

## 2) Token Types & Claims

### 2.1 Request Context Token (**RCT**) — short‑lived, per hop
- **Format**: JWT (JWS) or PASETO (v4.local/public). Signed by **ITI**.
- **TTL**: 1–5 minutes.
- **Transport**: `Authorization: Bearer <RCT>`.
- **Claims (example)**:
```json
{
  "iss": "https://auth.internal.example/",
  "kid": "r1-2025-10",
  "sub": "svc.api-gw",             // workload acting
  "aud": "svc.billing",            // exact next hop
  "act": {                         // actor chain (attribution)
    "tenant_id": "t_abc",
    "user_id": "u_123",            // or client_id for machine clients
    "client_id": "public-web"
  },
  "scp": ["invoice.read"],         // least privilege per hop
  "rid": "b7d7c3a2-...",
  "tid": "00-4bf92f3577b34da6a3ce929d0e0e4733-00f067aa0ba902b7-01",
  "pur": "customer_support_view",  // purpose-of-use
  "rsrc": { "tenant_id": "t_abc" },// optional hints for RLS
  "nbf": 173, "iat": 173, "exp": 173, // actual epoch seconds
  "jti": "rct-9c1a...",
  "act_chain": [
    {"by":"svc.api-gw","at":"2025-10-23T06:40:00Z"}
  ]
}
```

### 2.2 Work Token (**WT**) — for async job attribution
- **TTL**: just enough to cover pickup window (e.g., 15–30 minutes).
- **Stored**: in **message headers/attributes**; keep payload PII out of headers.
- **Optional binding**: include detached JWS over `payload_sha256` to prevent payload swapping.
- **Claims (example)**:
```json
{
  "iss": "https://auth.internal.example/",
  "sub": "svc.b",                 // producer workload
  "aud": "svc.worker",            // consumer workload
  "act": { "tenant_id": "t_abc", "user_id": "u_123" },
  "scp": ["invoice.read"],
  "rid": "b7d7c3a2-...",
  "tid": "00-...",
  "job": { "id": "job-42", "type": "invoice-index" },
  "pur": "background_indexing",
  "nbf": 173, "iat": 173, "exp": 173,
  "jti": "wt-54af...",
  "payload_sha256": "b64(SHA256(payload))"
}
```

> **Never** forward the external user token beyond the edge; always **exchange** at the ITI.

---

## 3) OAuth2 Token Exchange (RFC 8693 “On‑Behalf‑Of”) Examples

### 3.1 Edge: External → RCT
```
POST /token/exchange HTTP/1.1
Host: auth.internal.example
Content-Type: application/x-www-form-urlencoded
mTLS: spiffe://example.internal/ns/prod/sa/api-gw

grant_type=urn:ietf:params:oauth:grant-type:token-exchange&
subject_token_type=urn:ietf:params:oauth:token-type:jwt&
subject_token=<EXT_OIDC_TOKEN>&
requested_token_type=urn:ietf:params:oauth:token-type:jwt&
audience=svc.billing&
scope=invoice.read&
actor_token_type=urn:ietf:params:oauth:token-type:jwt&
actor_token=<WORKLOAD_SVID_OR_JWT>
```
**200 OK**
```json
{ "access_token": "<RCT-1>", "issued_token_type": "jwt", "expires_in": 120, "token_type": "Bearer" }
```

### 3.2 Service‑to‑Service: RCT → RCT (narrower, next audience)
Same endpoint; `subject_token=<RCT-inbound>`, `audience=<next‑service>`, `scope=<narrowed-scope>`.

### 3.3 Async: WT mint
Producer calls `/token/mint` with `{aud=svc.worker, job_id, scopes, exp}`; ITI returns **WT**.

---

## 4) Workload Identity & mTLS

- **Default**: SPIFFE/SPIRE issues SVIDs (X.509) to workloads; mutual TLS between services.
- ITI authorizes **who may mint** which audiences/scopes based on presented SVID and policy.
- If SPIFFE is not available, run your own CA (step‑ca, CFSSL) and pin service identities by certificate constraints (URI SANs).

---

## 5) Authorization Model (PDP + Enforcers)

- **PDP**: OPA (Rego) or Cedar server. Bundle policies and cache locally in sidecars.
- **Inputs** to decisions:
```json
{
  "workload_id": "svc.billing",
  "actor": {"tenant_id": "t_abc","user_id":"u_123","client_id":"public-web"},
  "scopes": ["invoice.read"],
  "resource": {"type":"invoice","tenant_id":"t_abc","id":"inv_789"},
  "action": "read",
  "purpose": "customer_support_view",
  "env": {"ip":"10.0.0.5","time":"2025-10-23T06:40:32Z"}
}
```

### Example Rego (OPA)
```rego
package authz

default allow = false

# Tenant scoping
tenant_match {
  input.actor.tenant_id == input.resource.tenant_id
}

# Scope check helper
has_scope(s) {
  some i
  s == input.scopes[i]
}

# Permit billing read if tenant matches and scope present
allow {
  input.workload_id == "svc.billing"
  tenant_match
  has_scope("invoice.read")
}

# Optional: Return row-level constraints
row_filter := {"tenant_id": input.actor.tenant_id}
```

### Example Cedar (optional)
```cedar
// Entities: Workload, Tenant, Invoice
permit(
  principal in Workload::"svc.billing",
  action in Action::"Read",
  resource in Invoice
)
when {
  principal.hasScope("invoice.read") &&
  resource.tenant_id == principal.actor.tenant_id
};
```

---

## 6) Data Plane Enforcement

- **Postgres/MySQL**: enable **RLS**; parameterize with `tenant_id` from validated token.
  - Example Postgres policy:
    ```sql
    ALTER TABLE invoices ENABLE ROW LEVEL SECURITY;
    CREATE POLICY tenant_isolation ON invoices
      USING (tenant_id = current_setting('app.tenant_id')::text);
    -- Set current_setting via SET LOCAL in connection pooler using verified token claims
    ```
- **ClickHouse**: use **Row Policies** with `tenant_id` condition.
  ```sql
  CREATE ROW POLICY tenant_isolation ON db.invoices
  AS PERMISSIVE FOR SELECT
  USING tenant_id = {tenant_id:String};
  ```
- **KMS/Encryption**: per‑tenant keys or encryption context; services must present matching `tenant_id` in context (bind at app layer if no KMS).

---

## 7) Message Bus Integration

- **Kafka/Redpanda**: put **WT** + `rid` + `traceparent` into **headers**. Payload is application data; avoid PII in headers.
- **RabbitMQ/NATS**: same, using properties/headers. Workers validate **WT** before processing.
- **Payload binding (optional)**: producer computes `payload_sha256` and ITI embeds it in WT; worker recomputes to prevent payload swapping.

---

## 8) Logging, Tracing, & Auditing

- **Propagate**: `traceparent`, `tracestate`, and `rid` across all hops (HTTP/gRPC and message headers).
- **Log** (structured): `{ts, rid, tid, tenant_id, client_id, workload_id, decision, policy_version, jti, aud}` — **no PII**.
- **Audit trails**: store PDP decisions and token exchanges (without secrets) for forensic reconstruction.

---

## 9) Security Hardening Checklist

- Rotate **issuer keys**; JWKS with `kid`; **HSM**/**softHSM** (e.g., PKCS#11) or Vault transit.
- **Audience** is exact service id; **short TTL** + `jti` and replay cache.
- **Idempotency keys** for external mutations.
- **Body binding** (hash) for sensitive operations.
- **Policy‑as‑code** with CI/CD; versioned bundles.
- Enforce **deny‑by‑default** in all PDPs and network policies (ingress/egress allow lists optional but not sufficient).

---

## 10) Reference Interfaces (for coding agent)

### 10.1 Internal Token Issuer (HTTP)
- `POST /token/exchange` — RFC 8693; requires mTLS. Issues **RCT** from external JWT or prior RCT.
- `POST /token/mint` — Issues **WT** for async jobs (requires producer workload identity).
- `GET /.well-known/jwks.json` — JWKS for JWT verification.
- `GET /healthz`

**Exchange Request JSON (alt to form‑urlencoded)**
```json
{
  "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
  "subject_token_type": "jwt",
  "subject_token": "<RCT or external>",
  "requested_token_type": "jwt",
  "audience": "svc.billing",
  "scope": "invoice.read",
  "actor_token_type": "x509-svid-jwt",
  "actor_token": "<proof of workload identity>"
}
```

**Response**
```json
{ "access_token": "<JWT>", "token_type": "Bearer", "expires_in": 120 }
```

### 10.2 Service Enforcer Middleware (pseudo)
```text
- Verify mTLS peer cert (SPIFFE ID)
- Extract Bearer RCT/WT
- Validate signature (JWKS cache), `exp`, `nbf`, `aud`
- Pull `actor`, `scopes`, `rid`, `tid`
- Call PDP: decision + optional row_filter
- On DB operation: set session var (tenant_id) or attach filter
- Propagate `traceparent` and `rid`
- For downstream call: exchange inbound RCT -> new RCT with next `aud` (least privilege)
```

### 10.3 Message Schema (headers)
```
headers:
  authorization: Bearer <WT>
  traceparent: 00-<traceId>-<spanId>-01
  rid: <uuid>
  content-digest: sha-256=:<base64(SHA256(payload))>:
payload: <opaque>
```

---

## 11) Minimal Local Stack (cloud‑agnostic)

- **PKI / CA**: step-ca or CFSSL for issuing workload certs (or **SPIRE Server**).
- **SPIFFE/SPIRE**: SVIDs for workloads + **SPIRE Agent** on nodes.
- **ITI**: small Go/Rust/Java service; signing keys in **HashiCorp Vault** (Transit) or **SoftHSM**.
- **PDP**: OPA sidecar per service; policy bundles served via static file or small bundle server.
- **Queue**: Kafka/Redpanda/RabbitMQ/NATS (docker-compose or k8s operators).
- **DB**: Postgres (with RLS) and/or ClickHouse (Row Policies).
- **Tracing**: OpenTelemetry SDKs + collector; Jaeger/Tempo for backend; logs via Loki/ELK.

**Bootstrap order (happy-path demo)**
1. Stand up PKI (step-ca) → issue SPIRE server/agent certificates → register workload SVIDs.
2. Launch ITI with Vault Transit key or local HSM, publish JWKS, and preload PDP policy bundles.
3. Start services/worker containers with shared enforcer middleware and mTLS configs.
4. Bring up message queue and Postgres; enable RLS policies keyed by `tenant_id` session variable.
5. Run smoke test: simulate customer call through edge, walk RCT exchanges, enqueue async job, and confirm traces/audit logs show the original tenant attribution end-to-end.

### Cloud Alternatives (drop-in, optional)
- **AWS**: IAM Roles for Service Accounts, KMS, MSK/SQS/SNS, RDS PG, X-Ray.
- **GCP**: Workload Identity, Cloud KMS, Pub/Sub, CloudSQL, Cloud Trace.
- **Azure**: Managed Identity, Key Vault, Event Hubs/Service Bus, Azure DB PG, App Insights.

---

## 12) Test Plan (what to automate)

1. **Happy path**: ext → RCT‑1 → RCT‑2 → WT → RCT‑3; verify PDP decisions and DB RLS.
2. **Scope reduction**: attempt action without scope → deny.
3. **Cross‑tenant access**: token with `tenant_id=A` on `tenant_id=B` resource → deny.
4. **Replay**: reuse expired `jti` → deny.
5. **Wrong audience**: RCT with `aud=svc.X` presented to `svc.Y` → deny.
6. **Payload swap**: WT hash mismatch → deny.
7. **Worker clock skew**: nbf/exp window handling.
8. **Key rotation**: new `kid` served via JWKS while old tokens still validate until expiry.

---

## 13) Appendix: Example Keys & JWKS

```json
{
  "keys": [
    {
      "kty": "RSA",
      "e": "AQAB",
      "n": "<modulus>",
      "kid": "r1-2025-10",
      "alg": "RS256",
      "use": "sig"
    }
  ]
}
```

---

## 14) FAQ

- **Why not pass the external token internally?** Breaks least privilege, harder to reason about audience, risk of leakage, and couples internal services to IdP semantics.
- **Per‑hop vs end‑to‑end token?** Per‑hop **reduces blast radius** and enforces audience; attribution is preserved via `act`, `rid`, `tid`, and `act_chain`.
- **Do I need SPIFFE?** Strongly recommended for automated workload identity; you can start with a homegrown CA but plan to migrate.

---

## 15) Reference Implementation Artifacts (Go + Python)

- `cmd/iti` (Go): runnable Internal Token Issuer with `/token/exchange`, `/token/mint`, `/.well-known/jwks.json`, and `/token/introspect` (the latter is a dev convenience so Python demos can validate tokens until local Ed25519 verification lands).
- `python/common`: shared helpers for calling the ITI. `TokenValidator` currently shells out to `/token/introspect`; swap with direct JWKS verification for production-grade flows.
- `python/services/service_a.py|service_b.py|service_c.py`: standalone internal services illustrating the first hop, sync handoff, and async consumer respectively.
- `python/services/worker.py`: simulates the async worker that resumes jobs and exchanges WTs for downstream RCTs.
- `python/services/context.py` & `python/services/util.py`: helpers for shared service wiring (validator context, external token construction).
- `python/services/demo_sync_flow.py`: CLI demo stitching the edge with Service A/B/C and the worker; highlights RCT and WT issuance per hop.
- `python/services/demo_async_flow.py`: focuses on the Work Token path (scheduler → worker → downstream service).
- `Taskfile.yml`: convenience invocations — `task iti:dev` (Go server), `task demo:sync-flow`, `task demo:async-flow`.
- `GOCACHE`: if the sandbox prevents writes to `~/Library/Caches`, prefix Go commands with `GOCACHE=$(pwd)/.gocache` (already `.gitignore`d).

**Taskfile commands (run ITI first)**
- `task iti:dev` — start the Go Internal Token Issuer (binds `127.0.0.1:8080`).
- `task services:edge` — drive the full sync+async flow via the edge orchestrator.
- `task services:svc-a` / `task services:svc-b` / `task services:svc-c` — run individual service demos to inspect hop-specific behavior.
- `task services:worker` — resume an async job and exchange the WT for the downstream RCT.
- `task demo:sync-flow` / `task demo:async-flow` — scripted happy-path walkthroughs for synchronous and asynchronous attribution.

> **Sandbox note**: if your environment blocks binding to `127.0.0.1:8080`, set `PORT` or run the Go binary with `--addr` override (future enhancement) before invoking the demos.

---

### Ready‑to‑Build: Tasks for the Coding Agent

- [ ] Implement **ITI** with `/token/exchange`, `/token/mint`, and JWKS; sign JWTs with Vault Transit (or SoftHSM) keys.
- [ ] Add **enforcer middleware** (Go/Java/Node/Python) to all services.
- [ ] Integrate **OPA** with policies above; build policy bundle CI/CD.
- [ ] Add **OpenTelemetry** propagation; emit `rid` and PDP decision logs.
- [ ] Configure **RLS/Row Policies** in DBs; pass `tenant_id` via session/parameters.
- [ ] Add **queue header** adapters for WT, `rid`, `traceparent` (+ payload digest).

---

**Contact points in code**: token verifier, token exchanger client, PDP client, DB filter injector, trace propagator, message bus header codec.
