# Zero to a verified outcome report

One binary (`capsulectl`) with its `capsulectl-book` plugin, a pack a person
can edit and recompile, and one command (`scripts/report.sh`) that judges a
day's recorded conversations against that pack's rubric, seals the result and
renders it. The output, an **outcome report**, is a
self-contained **`report.html`** you open offline in any browser; the sealed
bytes are verified in your browser, with nothing server-side to trust. This page builds it
from nothing, using only the latest released binaries and the current `main` of this
repository.

## Versions

Nothing on this page is pinned: step 1 asks GitHub for the latest `capsulectl`
release when you run it (the newest one that both capsule-cli and evidencebook
have published) and installs that, and step 2 takes the current `main` of this
repository. `capsulectl` and the book
plugin must be the same release: `plugin install` refuses a mismatch, and the
steps below use one variable, `V`, for both. If a step fails on a release newer
than the one this page was last run on, say so in an issue on this repository
instead of trying an older release by hand.

Status (last run by hand, evidencebook-skills#707, on its branch before merge): 2026-12-01, capsulectl v0.1.3 (capsule-cli 5db6adb, evidencebook af2a845), on macOS arm64, every command of this page typed in order. A record of what was run, not a pin: the page installs whatever is latest when you run it.

## Prerequisites

The commands below use `darwin-arm64` (Apple silicon). On another platform,
replace `darwin-arm64` with `linux-amd64` or `linux-arm64` in every download
and checksum command.

`python3` with `venv`, `git`, `jq`,
`gh` for the downloads. The scripts' few non-stdlib Python packages (`jevals`,
`rfc8785`, `pyyaml`, `jsonschema`) are listed in the repository's
`requirements.txt`; step 2 installs them into their own virtualenv.

## 1. Install `capsulectl` and the book plugin

Find the latest release, download both binaries for your platform
(`darwin-arm64`, `linux-amd64` or `linux-arm64`), check them against the
release's `SHA256SUMS` (the plugin's lists other binaries too, so the check
names the one file), and install the plugin. If GitHub cannot be asked, or has
no release that both repositories published, the block says which and prints
"Stop:", and downloads and installs nothing; stop there instead of picking a
version yourself. If any line after `capsulectl <version>` prints `FAILED` or an
error, stop there too and install nothing that was downloaded.

```sh
V=$(
  tags=$(git ls-remote --tags https://github.com/action-state-group/evidencebook 'refs/tags/capsulectl/v*') \
    || { echo "could not list evidencebook's capsulectl tags" >&2; exit 1; }
  for t in $(printf '%s\n' "$tags" | sed -n 's#.*refs/tags/capsulectl/\(v[0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\)$#\1#p' | sort -V -r); do
    a=$(curl -sSIL -o /dev/null -w '%{http_code}' "https://github.com/action-state-group/evidencebook/releases/download/capsulectl/$t/SHA256SUMS") \
      || { echo "could not ask GitHub about evidencebook capsulectl/$t" >&2; exit 1; }
    [ "$a" = 404 ] && continue
    [ "$a" = 200 ] || { echo "GitHub answered $a about evidencebook capsulectl/$t" >&2; exit 1; }
    b=$(curl -sSIL -o /dev/null -w '%{http_code}' "https://github.com/action-state-group/capsule-cli/releases/download/$t/SHA256SUMS") \
      || { echo "could not ask GitHub about capsule-cli $t" >&2; exit 1; }
    [ "$b" = 404 ] && continue
    [ "$b" = 200 ] || { echo "GitHub answered $b about capsule-cli $t" >&2; exit 1; }
    echo "$t"; exit 0
  done
  echo "no release that both capsule-cli and evidencebook have published was found" >&2
)
[ -n "$V" ] || echo "Stop: could not find a capsulectl release that both capsule-cli and evidencebook have published (any line above says why)." >&2
[ -n "$V" ] && echo "capsulectl $V" \
  && gh release download "$V" --repo action-state-group/capsule-cli \
      -p "capsulectl-$V-darwin-arm64" -p SHA256SUMS \
  && grep " capsulectl-$V-darwin-arm64\$" SHA256SUMS | shasum -a 256 -c \
  && mkdir -p ~/.local/bin && export PATH="$HOME/.local/bin:$PATH" \
  && install -m 0755 "capsulectl-$V-darwin-arm64" ~/.local/bin/capsulectl \
  && gh release download "capsulectl/$V" --repo action-state-group/evidencebook \
      -p "capsulectl-book-$V-darwin-arm64" -p SHA256SUMS --clobber \
  && grep " capsulectl-book-$V-darwin-arm64\$" SHA256SUMS | shasum -a 256 -c \
  && install -m 0755 "capsulectl-book-$V-darwin-arm64" ./capsulectl-book \
  && capsulectl plugin install ./capsulectl-book
```

`plugin install` prints `"version_check":"matches capsulectl <the version V
printed>"`. The release notes of each give a `gh attestation verify` command to
check the build attestation too. `capsulectl book --help` now lists the book
verbs (`book result build`, `book report build`, ...) that `report.sh` calls.

## 2. Get the skill and pack

```console
$ git clone https://github.com/action-state-group/evidencebook-skills.git
$ cd evidencebook-skills
$ python3 -m venv .venv && . .venv/bin/activate
$ pip install --quiet -r requirements.txt
```

A profile name is taken once per machine: to run this page again from the top,
start with a new `HOME` or pick another `--name`, because `profile create`
refuses a profile that already exists.

Steps 2 onward all run from inside this checkout. Stay there:
`capsulectl profile create` records its key-file paths exactly as given, so
generating keys in one directory and sealing from another breaks the profile
(seal fails with "invalid input or profile configuration").

`jevals` is how `scripts/judges/jev_judge.py` talks to Jev, and how the mock
backend below stands in for it with no key and no network call.

## 3. Compile the airline support outcomes pack

The first pack judges what a support conversation achieved: nine criteria in
three checks (policy compliance, task resolution, grounded communication). You
compile it yourself from its source. A person who wants different criteria
edits `packs/airline-support-outcomes/pack-source.yaml` (tier, wording, the
`not_applicable_verdict` / `within_fare_rules_recomputed` /
`done_in_full_refusal_aware` switches, the report template) and recompiles it.
`--out` names the directory the compiler writes into, beside the pack's source:

```console
$ python3 scripts/pack_compile.py compile packs/airline-support-outcomes/pack-source.yaml \
    --out packs/airline-support-outcomes/compiled
$ git diff --exit-code --stat -- packs/airline-support-outcomes/compiled && echo "compiled files unchanged"
compiled files unchanged
```

Compiling the unmodified source reproduces the committed `compiled/` files
byte for byte, which is what the second command checks. After an edit it
prints the changed files instead: that is the whole edit-and-rerun loop. The
judge below reads `compiled/compiled.json`.

## 4. The EU AI Act obligations pack, as shipped

The second pack checks the same conversations against the EU AI Act
obligations (38 clauses: 10 judged, 28 recomputed on the record itself). It is
the standard pack this repository ships, so nothing is compiled: the judge
reads `packs/eu-ai-act-obligations/compiled/compiled.json` as it is.
`packs/eu-ai-act-obligations/README.md` lists what a transcript can and cannot
show, and the clauses the report marks "could not be checked".

## 5. Set the Jev key (real runs only)

Skip this step for the mock path below. For a real run against Jev (the
hosted judge model service this pack's rubric runs on), set the key you got
from Jev onboarding, and never commit it:

```console
$ export TYPESAFE_API_KEY=<your-jev-api-key>
```

and add `--judge-backend live` to the judge call in step 8. Without a Jev key, an `OPENROUTER_API_KEY` reaches TypeSafe's `jev-1.13` through OpenRouter (served by TypeSafe; OpenRouter does not pin the patch build). Conversations then pass through OpenRouter as well as TypeSafe, without zero data retention.

## 6. Set up a book

```console
$ capsulectl key generate --output producer.seed > producer.json
$ capsulectl key generate --output checkpoint.seed > checkpoint.json
$ capsulectl profile create --name tau2 --type jsonl --jsonl-path ./store \
    --namespace tau2 --log-id tau2-airline --log book --operator tau2-demo \
    --signing-key-file producer.seed --trusted-key "$(jq -r .public_key producer.json)" \
    --checkpoint-signing-key-file checkpoint.seed --checkpoint-trusted-key "$(jq -r .public_key checkpoint.json)"
$ capsulectl store init --profile tau2
capsulectl: window: month (calendar months, UTC), closes 7 days after it ends, fixed for this store
{"log_id":"tau2-airline","spec_version":"capsule-cli-result/v1","status":"initialized","voice":"silent"}
```

`store init` fixes the store's window at its default, one calendar month
(UTC). The window belongs to the profile's own store. The conversations in
the next step do not go there: each goes to a case book of its own on the
profile's **case shelf** (`book/cases.db` under the store), an ordinary shelf
that is not windowed.

## 7. Backfill the 50 tau2 conversations, one case book each

This uses the full 50-case trial-0 set from the shipped `claude-3-7-sonnet`
tau2 airline results file, imported the way an agent host's logs are: a reader
writes the rows, `capsulectl book backfill run --case-books` imports them in
one pass, and each conversation becomes a **case book** (one book per source
case, here one per support conversation) with `provenance_mode` `backfilled`,
so the report reads as imported. A real producer seals its own agent
interactions here instead.

```console
$ python3 demo/quickstart/tau2_reader.py rows \
    --results airline-data/claude-3-7-sonnet-20250219_airline_default_gpt-4.1-2025-04-14_4trials.json \
    --case-books --no-handoff --spread-month 2025-11 --seed 1 --out ./tau2
$ capsulectl book backfill run --profile tau2 --case-books --source ./tau2/rows.jsonl > ./tau2/pass.json
$ capsulectl book case list --profile tau2 | jq '.cases | length'
50
```

The shipped file recorded all 50 conversations on one day. `--spread-month
2025-11 --seed 1` gives each day of November 2025 (an ended month) a random 0 to
3 of them, 50 in all, so the week and month reports below have days to show;
the same seed gives the same days on every run, and another seed gives another
spread. Each conversation keeps its clock time, and its case record states the
replay and keeps the original time. The replayed time is the host time the
backfill records, self-attested.

`--no-handoff` marks no row as a handoff, so the pass retains no Capsule of
its own. The reader writes one seal request per conversation, each naming the
import record of its own case book, and `book case publish` seals each into
that book:

```console
$ python3 demo/quickstart/tau2_reader.py cases --plan ./tau2 --pass ./tau2/pass.json
$ jq -r '.conversations[] | "\(.task_id) \(.book_id)"' ./tau2/plan.json | while read -r task case; do
    capsulectl book case publish --profile tau2 --case "$case" --request "./tau2/requests/task-$task.json" > /dev/null
  done
```

`book case list` also takes `--person ID`. The listing comes from your own
copy of the book: the person is stored as a commitment, so a copy given to
anyone else carries the commitment only.

<<<STEP6>>>
## 8. Judge, roll up, seal and render, in one command

`scripts/report.sh` runs `run_daily.py` (nine criteria per case,
one judge request per conversation), `rollup_day.py`, `capsulectl book result
build`, a fresh checkpoint, `disclose`, and `book report build`. Mock backend,
no key, no network call:

```console
$ scripts/report.sh --spec packs/airline-support-outcomes/compiled/compiled.json \
    --profile tau2 --date "$DAY" --out report.html --capsulectl capsulectl \
    --attach-input-originals
```

`run_daily.py` closes the day it judges. On the release this page was last run against, a second run of the
same day finds the day already closed and seals nothing new; `report.sh` then stops at the last
step only because `report.html` already exists and is never overwritten, so give
it another `--out` path. To judge the same conversations afresh, redo steps 4
and 5 for a new book.

The last lines show `"verification":"pass"`, `"verdict":"VALID"` and
`"unsupported_claims":0`. That checks the evidence chain, not the judging:
on the mock backend the verdicts are a deterministic hash of each request, so
the page's met / not-met numbers are placeholders and resolve no conversation.
Swap in a key (step 5) for real verdicts. **`report.html` lands at the `--out` path**: here
`./report.html` inside your checkout. Open it in any browser. It is
self-contained (the viewer runtime, including its WebCrypto verification, is
embedded) and it **verifies offline**, with no server and no network call.
`report.sh --help` documents `--title`, `--seal` (writes the page's own digest
into the book and checks it back) and the other options.

## 9. What `--attach-input-originals` does

It is opt-in: it passes the same flag to `capsulectl disclose`, which reads
each published capsule's retained input original from the book's **artifact
store**, checks it against the capsule's `agent_input_digest`, and carries it
in the bundle (extension `capsulectl/agent-input-originals/v1`). The Result v0
that `rollup_day.py` writes cites each conversation's case record beside its
reports, so the page's drill-down shows each conversation's full transcript.
Leave the flag off and the bundle carries digests only: the page then shows
verdicts and evidence but no transcripts. The flag discloses the raw
conversations, not just their digests; use it only when that is intended.

## 10. What the page shows

Every term the page prints (pack, version, criteria and their wording) is read
from the sealed claims and reports, or marked "not stated". The pack's
`presentation.json` block (wording of the questions and criteria) is the
producer's text, carried outside the signed records; the sealed Result pins
its SHA-256, so a block changed after sealing reads as unsigned producer text.
Verdicts and counts always come from the signed claims.
The cases here were imported (each case record states `provenance_mode` `backfilled`),
so the Result carries a coverage report counting them and the page opens with the line
"Imported: the records behind this result were all backfilled after the fact; none was
recorded at the time."

## What this page does not cover

- **A real Jev run.** The commands above use the mock backend, whose verdicts
  are a deterministic hash of the request, so the mock report resolves no
  conversations. Swap in a key per step 5 for real verdicts.
- **Judge accuracy.** Against a 15-conversation expert-rated set, the judge
  (`jev-1.13.0`, this rubric) returned 6 false passes; see
  [`jev-judge.md`](jev-judge.md). A judged `met` is the judge's reading, not
  ground truth.
- **A tagged `evidencebook-skills`.** This repository has no tags or release
  process, so step 2 takes `main`. Someone who must hold a fixed version of it
  checks out a commit of their own choosing and keeps it.
