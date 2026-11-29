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
- The object is exactly the seller's own directory (`home/<seller>`), never the seed home: that also holds the adjudicator's
  and the sample buyers' keys. `seed.py` makes all sellers in one home with one `HELD_FROM` gate, so `hosted/seed_one.py`
  makes one seller's profile and sample history by calling `party`/`flow`/`seed.sample_deal` (no edit to `seed.py`) and
  tars only that directory. The base card is cut by the seed job only after the sample deals' held-from minute
  (`seed_one.py` replicates `seed.py`'s gate and records it inside the tar), so every guest's first card counts the sample
  deals held.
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
- One instance only is a requirement, not a hope: Cloud Run may briefly exceed max instances, and a second instance would
  fork the same key independently. Residual risk, accepted and bounded rather than designed away: a mutating call
  (`agree`, `paid`, `statement`, `dispute`, `named`) from a key with no fork on this instance is refused with `REFUSED: this
  seller restarted; start the deal again`, so the buyer starts over instead of mixing two books; reads from an unbound key
  get the base (an empty `deal_list`), which the buyer's `wait` keeps polling. A generation token carried by the buyer
  was considered and declined: it changes the #524 protocol for a burst that max instances 1 makes rare, and the cost of the
  rare case is one restarted deal. Tested with two instances sharing nothing.
- One exclusive lock per fork covers incoming writes, a step round, card publication and eviction (the steps check a
  done-marker, act, then write it: two overlapping requests would otherwise seal a step twice). A round runs in a worker
  thread that holds the fork's lock until the round ends, however long a step takes (each capsulectl call is bounded by
  `CORE_TIMEOUT_S` 90 s, a stamp wait by `CARD_STAMP_WAIT_S` plus one stamp in flight); the request waits for the worker at
  most 40 s (under the 60 s request timeout) and then returns what it has. A request that finds the lock held answers
  HTTP 429, which the buyer retries with backoff (request 6); `REFUSED:` stays for terminal refusals, which the buyer does
  not retry. So a stalled witness can delay a guest but cannot make two rounds overlap or outlive the lock. Tested with a
  stub step that stalls past the deadline.
- One `SellerAgent` per fork, built once and cached (its constructor advertises, and `republish(now=True)` can wait up to
  12 s on the witness); a round is the loop body (the eight steps and the cadence-gated `republish()`, so a finished deal
  shows in the fork's card), eviction calls `stop()`. If the hosted witness is down, stamps stay pending and cards publish
  without receipts (`keep_stamped`); the guest text says so.
- A guest is the key that signs its requests (already authenticated, bound to deals by #524). Only a deal-binding call
  (`from`, `offer`) forks; `ard_get`, `deal_list` and any other call from an unbound key is answered from the base (its
  ard.json, commitment and card), so a throwaway key cannot use up forks. The first binding call forks the base: it copies the base profile (same seller key, same sample book) into `forks/<guest key_id>/` and every
  later call of that key reads and writes only that fork. Two guests never share a book, a card, a binding or an outbox.
- The public `ard.json` and commitment are built from the base and never change after the seed. Each fork's own History
  card is served to its guest only (`ard_get /cards/<seller>.json`, a path the discovery lane adds). The sample history in
  every guest's first card is therefore the demo's (Alder 15, Kestrel 10, all held); a guest's deal counts in that guest's
  card alone.
- Limits, all checked before any capsulectl call, all with a plain `REFUSED:` line or HTTP 429, and tested offline:

| What | Limit |
|---|---|
| request body | 1 MiB (already in `seller_mcp`), 5 s to read |
| requests | per key 300 per minute and per client address 600 per minute (the last `X-Forwarded-For` entry Google adds); the buyer's `wait` polls every 0.3 to 0.5 s (`link.py`), so the numbers are set above that poll rate with margin, from its measured request count per deal, and the buyer retries HTTP 429 with backoff (request below) |
| unsigned or bad-signature requests | rejected first (no fork, no disk); counted against the client address |
| forks per seller | 40 live; a new guest past 40 evicts the least recently used fork idle 30 minutes or more, else is refused ("this seller is serving its most guests; try again in a few minutes") |
| per fork | 5 deals made by the guest (the copied sample history is not counted), and a disk budget of the base's measured size plus 16 MiB of growth, measured on a real seeded profile before the number is fixed (the seed leaves intermediate files per sample deal) |
| retention | a fork is deleted after 6 hours idle, and with the instance when it is recycled (the base is untouched) |
| payment | simulated rail only; the entrypoint has no real-rail code path or configuration |

A guest whose instance is recycled mid-deal loses that deal and starts again (stated in the guest README text). The base
is never lost. The seed job publishes with a create-only write (`if-generation-match=0`) and refuses when the object exists, so
a repeated or concurrent job cannot replace an identity; replacing one means deleting the object first (tested with two
concurrent seeds against the local-directory store).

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
about 3.5 USD a month, 0 with the free tier unused by others. Exposure, stated plainly: rate limits bound request counts, not busy time, and a rejected request still reaches the billable
container; two instances busy all month at 1 vCPU/1 GiB would cost about 137 USD in CPU and memory alone (plus requests). Max
instances 1, concurrency 20 and the 60 s timeout bound it to that. A budget alert at 20 USD is a Steven step (2b); if it fires,
the response is `gcloud run services update <service> --scaling=0` on both services (Cloud Run's documented way to disable a
service; the bucket base is kept, instance-local guest forks are not preserved) until someone looks.
Verified later against a measured bill and the pricing calculator before the deploy gate.

## 7. Tests

Offline (CI): 
Fork manager (copy, isolation of two keys, eviction, TTL, caps), rate limiter, the limits layer over ASGI with the real
`httpsig`, the state store against a local-directory stand-in for the bucket (restore, upload, no key bytes in any log
line), host header acceptance, `/healthz`, refusal of every unsigned path, and a check that the image's files and the
repository hold no seed or key (`git ls-files` scan), a signature verified behind TLS termination (client signs the
`https://<host>/mcp` target, server sees `http` plus `X-Forwarded-Proto`), generations, the per-fork lock under overlapping
calls, a stalled step against the round deadline, create-only seed.

With the real binaries (my local run, not CI's fast set): restore a seeded profile at a different absolute path, run two guests
through delivery and both statements using only signed requests, check that the base and the other fork are byte-identical
afterwards and that each fork's card verifies (`capsulectl verify --bundle`). Then the deployed buyer-only hand run (DNS, TLS,
signatures, a restart in the middle).

## 7b. First build step: fork relocation

`Party.create` runs `deal init --dir <abs>/deal` (party.py:177); if the profile yaml records that absolute path, a copied
fork would open the base's book (shared book, the contamination this design exists to prevent) or fail. Before anything
else is built: seed one seller with the real binaries, copy its directory to another absolute path, run one deal step from
the copy and assert the base is byte-identical. If the profile pins the path, the fork rewrites it at copy time or the seed
inits with a home-relative dir. The design stands or changes on that test.

## 8. Requests to the discovery lane (exact; its files, not edited here)

1. `dnsaid.decide`: accept a record whose target is a host under the zone's domain at port 443 as `https://<target>/mcp`
   (SVCB-named `*.yzhang.io` only; the buyer signs requests with its deal key, so it must not follow any other host);
   keep the 127.0.0.1 path.
2. `seller_mcp.ard`: also serve `/cards/<seller>.json`; `flow.fetch_card` reads it through `link.ard_get` when the seller is
   reached through a remote endpoint (today it reads the card from the local stage folder).
3. `seller_mcp`: the hosted request target is `https://<public host>/mcp` while the server sees plain HTTP behind Google's
   TLS termination, and `_Signed` rebuilds the signed target as `http://<Host>...` (seller_mcp.py:279-283), so every signed
   hosted request would be 401. Needed: `_Signed` takes the public origin (a constructor parameter, or `X-Forwarded-Proto`
   when set by the hosting layer) and the Host the MCP transport accepts; the local HTTP path stays as is.
4. `buyer.dispute`: against a hosted seller, one plain refusal line (section 4).
5. README/RUNBOOK guest section (buyer-only install, what a guest sees, the limits in plain words); asked of the twin and
   Sherlock2 before it is written, since a guest reads it.
6. `link`: treat HTTP 429 as retryable with backoff, not as an endpoint that is down.
7. Optional: `ard.publisher` for the hosted sellers is the DNS-AID name, not `alder.test`.
