# Hosting Alder and Kestrel on Cloud Run (evidencebook-skills#526)

Status: plan, before code. Stacked on `claude/eskills-dnsaid-discovery` (#524). Everything here lives in `demo/ard/hosted/`;
what the buyer side must change (other lane's files) is listed under "Requests to the discovery lane".

## 0. What is hosted, and what is not

Each seller (Alder, Kestrel) is one Cloud Run service (project `fluxxom`, `us-central1`) that runs the existing code:
`seller_mcp.SellerEndpoint` (signed MCP endpoint, #524), the seller's ARD entry and signed evidence commitment
(`discovery.SellerOrigin`), and the seller's capsulectl-deal profile (`flow.SellerAgent` steps). The guest runs only the
buyer side (Maya, her local stage with the registry/catalog stand-ins and her own local adjudicator profile). The rail is
the simulated one; no payment code is reachable.

## 1. Names (checked against dns-aid-core 0.28.1 `core/discoverer.py` `_query_single_agent`, lines 633-830)

The client asks `SVCB <name>.<domain>` (the flat owner, `alder.yzhang.io`), falls back to `HTTPS` on NoAnswer, follows an
AliasMode record (priority 0) once, and takes `target`, `port` (default 443) and hints from the ServiceMode record. A CNAME
at `alder.yzhang.io` would answer the SVCB query with NoAnswer at its target (ghs.googlehosted.com), so the flat owner
cannot be the Cloud Run mapping. Cloud Run's domain mapping for a subdomain is a CNAME record (its doc: "Select the type
returned in the DNS record ...: A, AAAA, or CNAME"; exact values from `gcloud beta run domain-mappings describe`).

| Owner name | Record | Carries |
|---|---|---|
| `_index._agents.yzhang.io` | `TXT agents=alder:mcp,kestrel:mcp` | the zone index (as #524) |
| `alder.yzhang.io`, `kestrel.yzhang.io` | `SVCB 1 alder-svc.yzhang.io. port=443` (no ipv4hint) | the DNS-AID identity; points at the host below |
| `alder-svc.yzhang.io`, `kestrel-svc.yzhang.io` | `CNAME` to the mapping's target (value given by `domain-mappings describe` after the mapping exists) | the Cloud Run domain mapping, TLS certificate, `/mcp` and `/.well-known/ard.json` |

So the seller's HTTPS name is `<seller>-svc.yzhang.io`, not `<seller>.yzhang.io` as the issue text says; the flat owner stays
SVCB-only. The ARD entry's `url` and the commitment's endpoint name the `-svc` host. Records are delivered to the
coordinator as text; nobody but Ethan writes to yzhang.io.

Risk stated: Cloud Run domain mappings are Preview ("not production-ready ... not recommended for production services", Cloud
Run docs, mapping-custom-domains; us-central1 is listed as supported; certificate issuance "usually about 15 minutes but up
to 24 hours"). The alternative the doc recommends is a global external Application Load Balancer, which bills a forwarding
rule around the clock (not costed here; it would not fit the under-20-USD plan with two services without a price check).
This plan keeps Ethan's choice (CNAME to a domain mapping) and treats mapping latency as acceptable for a demo.

## 2. Where keys and books live

- Private bucket `gs://fluxxom-ard-demo-state` (uniform bucket-level access, no public member, `us-central1`), holding
  one object per seller: `base/<seller>.tar`, the seller's capsulectl-deal profile after the seed (its key and the 15 or 10
  sample deals). The image holds none of it; the repository holds none of it.
- The seed runs as a Cloud Run Job from the same image (`entrypoint seed <seller>`): it makes the profile and the sample
  history with `seed.py`'s code, then uploads the tar. The key is generated inside Google's network and is never printed or
  logged (the entrypoint logs key ids only, the public half). Nothing passes through a laptop.
- A redeploy replaces only the image: at boot the service downloads `base/<seller>.tar` into local disk. Same key and same
  book after any restart or redeploy. Replacing a seller's identity means deleting its object and rerunning the seed job.
- Reading the tar needs bucket object access, which the service's runtime account has (the default compute account holds
  Editor). Editor can read the object too (it is not a Secret Manager value); a Secret Manager design needs an IAM grant
  from Steven, so it is not used. This is a stated trade-off: the demo seller keys protect no money.
- Steven-only steps (Editor cannot do them): (a) `allUsers` `roles/run.invoker` on both services (an IAM policy change; the
  org may also restrict it, to be seen at deploy); (b) a budget alert on the billing account (optional, billing admin).
  Ethan-only: verify `yzhang.io` for the Google account that creates the mappings (Search Console / `gcloud domains
  verify`), and publish the DNS records.

## 3. Guests, isolation and what the sample history stays

- The seller process is request-driven: CPU is billed only while a request runs (min instances 0, max instances 1 per
  seller, concurrency 20, request timeout 60 s). No background loop: after each `deal_put` and each `deal_list`/`deal_get` the
  hosted entrypoint runs one round of `SellerAgent`'s steps for that guest's fork (`start=False`; the buyer's `wait` already
  polls `deal_list`, which is how steps keep moving).
- A guest is the key that signs its requests (already authenticated, bound to deals by #524). On its first signed call the
  seller forks the base: it copies the base profile (same seller key, same sample book) into `forks/<guest key_id>/` and every
  later call of that key reads and writes only that fork. Two guests never share a book, a card, a binding or an outbox.
- The public `ard.json` and commitment are built from the base and never change after the seed. Each fork's own History
  card is served to its guest only (`ard_get /cards/<seller>.json`, a path the discovery lane adds). The sample history in
  every guest's first card is therefore the demo's (Alder 15, Kestrel 10, all held); a guest's deal counts in that guest's
  card alone.
- Limits, all checked before any capsulectl call, all with a plain `REFUSED:` line or HTTP 429, and tested offline:

| What | Limit |
|---|---|
| request body | 1 MiB (already in `seller_mcp`), 5 s to read |
| requests | 60 per minute per key, 300 per minute per client address (the last `X-Forwarded-For` entry Google adds) |
| unsigned or bad-signature requests | rejected first (no fork, no disk); counted against the client address |
| forks per seller | 40 live; a new guest past 40 evicts the least recently used fork idle 30 minutes or more, else is refused ("this seller is serving its most guests; try again in a few minutes") |
| per fork | 5 deals, 60 files, 16 MiB on disk |
| retention | a fork is deleted after 6 hours idle, and with the instance when it is recycled (the base is untouched) |
| payment | simulated rail only; the entrypoint has no real-rail code path or configuration |

A guest whose instance is recycled mid-deal loses that deal and starts again (stated in the guest README text). The base
is never lost.

## 4. The adjudicator step

Today the adjudicator's files go by a shared folder on one computer. A guest's buyer and a hosted seller share none, and
the hosted adjudicator is evidencebook#861 PR 3 (README, "What is not there yet"). Decision: a guest's run is one deal
through delivery and both statements, naming the guest's own local adjudicator (the offer's adjudicator key and rules page
are the guest's local stage, as today). A dispute against a hosted seller is refused by the buyer with one plain line
that says disputes need the local testbed. The full two-deal story (dispute, ruling, deal 2) stays the presenter's local
path. Needs a buyer change (below).

## 5. Image and entrypoint

`hosted/Dockerfile` (python slim, non-root) installs the Python dependencies, the latest published capsulectl release
with its book and deal plugins (capsule-cli and evidencebook releases, as `setup.sh` resolves them; the resolved
versions and SHAs are printed by the build and written to the image's `/etc/ard-hosted-build`), and the evidencebook Goose
reference the demo's `_paths.py` needs, then copies `demo/ard`. `hosted/server.py` is the entrypoint: `serve <seller>`
(restore base, start the ASGI app on `$PORT`) and `seed <seller>`. The ASGI app wraps `SellerEndpoint.app()` with the
limits layer, `/healthz` (no state), `/.well-known/ard.json` and `/commitments/...` from the base. Hosted Host headers
must pass the MCP transport's host check (`streamable_http_app(host="127.0.0.1")` in #524 may reject
`alder-svc.yzhang.io`); checked in a test, with a request to the discovery lane for a parameter if it does.

## 6. Cost, USD per month (Cloud Run Tier 1, request-based, us-central1; rates from the Cloud Run pricing page via search
result: vCPU 0.000024 per second, memory 0.0000025 per GiB-second, 0.40 per million requests, free per billing account:
180,000 vCPU-s, 360,000 GiB-s, 2 million requests)

Assumption: 200 guest deals a month across both sellers, each keeping an instance busy about 10 minutes with 1 vCPU and
1 GiB: 120,000 vCPU-s and 120,000 GiB-s. Inside the free tier; with no free tier left (fluxxom's other services use it):
2.88 + 0.30 + about 0.01 (requests) = about 3.2. Storage and registry: under 0.2 (bucket under 1 GB at 0.02 per GB; two
images). Domain mappings and Cloud Run Jobs for the seed: no charge beyond the same CPU/memory seconds. Plan total:
about 3.5 USD a month, 0 with the free tier unused by others. Ceiling if both services were saturated all month at
1 vCPU/1 GiB (which the limits above prevent): about 137 USD, so a budget alert at 20 USD is a Steven step (2b).
Verified later against a measured bill and the pricing calculator before the deploy gate.

## 7. Tests (no network)

Fork manager (copy, isolation of two keys, eviction, TTL, caps), rate limiter, the limits layer over ASGI with the real
`httpsig`, the state store against a local-directory stand-in for the bucket (restore, upload, no key bytes in any log
line), host header acceptance, `/healthz`, refusal of every unsigned path, and a check that the image's files and the
repository hold no seed or key (`git ls-files` scan).

## 8. Requests to the discovery lane (exact; its files, not edited here)

1. `dnsaid.decide`: accept a record whose target is a host under the zone's domain at port 443 as `https://<target>/mcp`
   (SVCB-named `*.yzhang.io` only; the buyer signs requests with its deal key, so it must not follow any other host);
   keep the 127.0.0.1 path.
2. `seller_mcp.ard`: also serve `/cards/<seller>.json`; `flow.fetch_card` reads it through `link.ard_get` when the seller is
   reached through a remote endpoint (today it reads the card from the local stage folder).
3. `seller_mcp.app`: allow the endpoint's public Host (a parameter), if the host check rejects it.
4. `buyer.dispute`: against a hosted seller, one plain refusal line (section 4).
5. README/RUNBOOK guest section (buyer-only install, what a guest sees, the limits in plain words); asked of the twin and
   Sherlock2 before it is written, since a guest reads it.
6. Optional: `ard.publisher` for the hosted sellers is the DNS-AID name, not `alder.test`.
