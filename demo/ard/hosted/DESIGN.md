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
- A redeploy replaces only the image: at boot the service restores `live/<seller>.tar` (else `base/<seller>.tar`) into local
  disk. Same key and same book after any restart or redeploy (section 3). Replacing a seller's identity means deleting its object and rerunning the seed job.
- Reading the tar needs bucket object access, which the service's runtime account has (the default compute account holds
  Editor). Editor can read the object too (it is not a Secret Manager value); a Secret Manager design needs an IAM grant
  from Steven, so it is not used. This is a stated trade-off: the demo seller keys protect no money.
- Steven-only steps (Editor cannot do them): (a) `allUsers` `roles/run.invoker` on both services (an IAM policy change; the
  org may also restrict it, to be seen at deploy); (b) a budget alert on the billing account (optional, billing admin).
  Ethan-only: verify `yzhang.io` for the Google account that creates the mappings (Search Console / `gcloud domains
  verify`), and publish the DNS records.

## 3. Guests, one shared book per seller, and its reset policy

Sherlock2's ruling (buzz://message?channel=0d760ea3-529d-4dec-b309-24184967f8e0&id=82d3babf03a960bb7fe85e3c66e2d8b4db1b5ab777365736e2059c89a3bc976b):
the seller's History card is the seller's own record and counts every deal, guests' included. A guest sees only counts, never
another guest's key, deal ids or files. So there is one book per seller (no per-guest forks; an earlier draft forked the book
per guest and is replaced).

- Request-driven: CPU is billed only while a request runs (min instances 0, max instances 1 per seller, concurrency 20,
  request timeout 60 s). No background loop: after each `deal_put` and `deal_list`/`deal_get` the hosted entrypoint runs one
  round of the one cached `SellerAgent` (`start=False`; the buyer's `wait` already polls `deal_list`, which moves steps along).
  A round is the loop body (the eight steps and the cadence-gated `republish()`, so a finished deal shows in the card).
- One exclusive lock per seller covers incoming writes, a round, card publication and the snapshot (steps check a done-marker,
  act, then write it, so two overlapping rounds would seal a step twice). A round runs in a worker thread that holds the
  lock until it ends, however long a step takes (each capsulectl call is bounded by `CORE_TIMEOUT_S` 90 s, a stamp wait by
  `CARD_STAMP_WAIT_S` plus one stamp in flight); the request waits for it at most 40 s and returns what it has. A request that
  finds the lock held answers HTTP 429, which the buyer retries with backoff (request 6); `REFUSED:` stays for terminal
  refusals, which the buyer does not retry. Rounds serialize, so guests at once queue behind each other's steps: throughput
  is measured with the real binaries (several guests at once) before the limits are fixed; if it is too slow the answer is a
  guest cap below, not a second book.
- Who sees what: the signing key binds each deal (#524), so a guest's `deal_list`, `deal_get` and `deal_withdraw` reach only
  its own deals. The card and the commitment are public counts. Nothing returns another key, a deal id or a file.
- The live book must survive scale-to-zero, a restart and a redeploy (acceptance), so the seller's directory is snapshotted to
  the private bucket as `live/<seller>.tar` after each round that changed it, with a generation-match precondition on the
  generation this instance loaded. Boot restores `live/` if present, else `base/`. If a snapshot is refused because another
  instance wrote first (Cloud Run may briefly exceed max instances), this instance answers 503 until it reloads, so two
  books can never diverge and no generation token is needed. The tar's size is measured on a real seeded profile; if a
  snapshot per round is too heavy it is taken at the end of a deal step set instead.
- If the hosted witness is down, stamps stay pending and cards publish without receipts (`keep_stamped`); the guest text says so.

### Reset policy

Guests' deals move the card (one guest's no-show or abandoned deal stays in everyone's counts), so the book is reset to the
seed:

- Scheduled: weekly (Cloud Scheduler calls an authenticated reset job; the service's `live/` object is replaced by `base/`),
  and early when the live book holds 50 guest deals, whichever comes first; the cap also stops new guest deals ("this seller
  is at its guest limit until its weekly reset") if reset cannot run.
- A reset runs only when no deal is open and the last request is 30 minutes old (else it waits, retried each hour); a reset in
  the middle of a guest's deal is refused, never done.
- A reset restores the seed book, key unchanged: the card's counts go back to the sample history (Alder 15, Kestrel 10, all
  held). The card is signed by the same key, so a buyer that cached an old card sees a different, still valid card.
- The README says this in plain words: a hosted seller's History is a demo's, reset weekly, and counts guests' deals until then.
- Never a reset by hand with a key change: replacing an identity means deleting `base/` and rerunning the seed job.

Limits, all checked before any capsulectl call, with a plain `REFUSED:` line or HTTP 429, tested offline:

| What | Limit |
|---|---|
| request body | 1 MiB (already in `seller_mcp`), 5 s to read |
| requests | per key 300 per minute and per client address 600 per minute (the last `X-Forwarded-For` entry Google adds), set above the buyer's `wait` poll rate (0.3 to 0.5 s, `link.py`) from its measured request count per deal; the buyer retries HTTP 429 |
| unsigned or bad-signature requests | rejected first (no disk, no capsulectl); counted against the client address |
| per key | 3 open deals and 40 files; a key that exceeds them is refused |
| per seller | 50 guest deals between resets (above), at most 20 open deals at once |
| payment | simulated rail only; the entrypoint has no real-rail code path or configuration |

The seed job publishes `base/` with a create-only write (`if-generation-match=0`) and refuses when the object exists, so a
repeated or concurrent job cannot replace an identity (tested with two concurrent seeds against the local-directory store).

## 4. The adjudicator step

Today the adjudicator's files go by a shared folder on one computer. A guest's buyer and a hosted seller share none, and
the hosted adjudicator is evidencebook#861 PR 3 (README, "What is not there yet"). Sherlock2's ruling: in v1 a guest's run ends at the completed deal, and the guest screen says disputes are not in the guest
run; a hosted adjudicator, labelled a stand-in, is #526-p2 (not this lane). The meeting run keeps the dispute (local). So: a guest's run is one deal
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

## 3b. Whether guests' deals count on the card: a configuration

Sherlock2's call so far is yes (counts only, with the reset above); it is still open with her. The book sits behind one seam,
`BookProvider.book_for(key_id) -> directory`: `shared` (built now) returns the seller's one book; `fork` returns a per-key copy
of the base (the earlier draft: a guest's deals count in that guest's card alone, nothing is shared, no reset needed). The
choice is the environment variable `ARD_HOSTED_BOOK=shared|fork`; the rest (limits, snapshot, rounds) works on whichever
directory the provider returns. `fork` is only the provider interface until she rules.

## 3c. Version skew: a guest's released buyer against the hosted sellers

A guest installs the latest published capsulectl release (`setup.sh` default); the hosted image is built from this repository
and the same rule resolves its capsulectl, so skew arises when a release is published after the last image build, or when
`main` changes the demo's own wire (tool names, `httpsig`) after a guest's checkout. Compatibility stated:

- Deal records are capsulectl-deal's x-deal-v1 files; capsulectl and its plugins check each file they receive and refuse an
  incompatible one with their own message, so a skewed pair fails at a file, never silently.
- The demo's own wire (the five MCP tools and the signature profile) carries a `WIRE` integer the seller reports in
  `ard_get /build.json` (with the capsulectl version and demo commit); the buyer compares it before the first deal and says
  in one plain line when it differs, instead of failing at a file (a change in the discovery lane's files, section 8).
- The seller image is rebuilt and redeployed whenever a new capsulectl release is published: a nightly check
  (`hosted/check_skew.py`, no secrets, a read of the release list) prints the latest release and the image's; a difference is
  a `ci-red` issue, so the hosted sellers never stay behind a release a guest installs. The image's versions are in
  `/etc/ard-hosted-build` and `/build.json`.

## Gate: nothing live before Steven's go

Sherlock2 asked Steven for his go: a public service is a public surface and Cloud Run is spend. This lane builds and tests
locally and does not deploy, map a domain or ask for a DNS record to be published until the coordinator relays that go.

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
service; the bucket's base and live objects are kept) until someone looks.
Verified later against a measured bill and the pricing calculator before the deploy gate.

## 7. Tests

Offline (CI): 
Rate limiter and per-key/per-seller caps, reset policy (weekly, 50 deals, only when idle), key isolation of two guests, the limits layer over ASGI with the real
`httpsig`, the state store against a local-directory stand-in for the bucket (restore, upload, no key bytes in any log
line), host header acceptance, `/healthz`, refusal of every unsigned path, and a check that the image's files and the
repository hold no seed or key (`git ls-files` scan), a signature verified behind TLS termination (client signs the
`https://<host>/mcp` target, server sees `http` plus `X-Forwarded-Proto`), snapshot generation-match refusal between two instances, the per-seller lock under overlapping
calls, a stalled step against the round deadline, create-only seed.

With the real binaries (my local run, not CI's fast set): restore a seeded profile, run two guests
through delivery and both statements using only signed requests, check that each guest sees only its own deals, that the card counts both guests' deals, and that it verifies (`capsulectl verify --bundle`). Then the deployed buyer-only hand run (DNS, TLS,
signatures, a restart in the middle).

## 7b. First build step: snapshot and restore

The book is one capsulectl-deal profile directory restored on a fresh instance, possibly at another absolute path
(`Party.create` runs `deal init --dir <abs>/deal`, party.py:177). Before anything else is built: seed one seller with the
real binaries, tar it, restore it at a different absolute path, run one deal step and check the card; measure the tar size and
the time of a round with several guests at once. If the profile pins the absolute path, restore at the same path (the
container's path is fixed, so that is free).

## 8. Changes to the discovery lane's files (made in this PR after #524 merges and this branch is rebased; the coordinator widens the Files line then; none are made now)

0. Sherlock2's condition: every hosted seller's listing and screen says it is a demo seller run by Action State on a demo
   domain, not an independent business (the ARD entry's description or displayName from `ard.manifest`, and the buyer's screen
   line that names the seller); and the guest screen says disputes are not in the guest run.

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
