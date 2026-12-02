#!/usr/bin/env bash
# docs/OUTCOME-REPORT-QUICKSTART.md, run as it is written, for both packs (evidencebook-skills#748): a book and its
# default-window store, the 50 tau2 conversations spread over an ended month with a fixed seed and backfilled
# into one case book each, the airline pack compiled from its source, then scripts/run_case_set.py over the case
# shelf for the airline outcomes pack (all 50) and the EU AI Act obligations pack (one person's five, until
# evidencebook#1216), mock judge. Each page must verify (VALID, 0 unsupported claims) and is read in a headless
# Chrome for its case lines and its could-not-decide / could-not-be-checked wording.
#
#   tests/quickstart_guide.sh [LOG_FILE]
#
# Environment:
#   CAPSULECTL   a capsulectl binary that loads the capsulectl-book plugin (required; CAPSULECTL_PLUGIN_ROOTS names the
#                plugin's folder when it is not on a default root). The book plugin must carry case sets (evidencebook#1210).
#   CHROME       a Chrome to draw the pages (default: the usual places); none is NOT RUN and fails the run
#
# The judge is the mock backend, so no model reads a conversation and no key or network call is used.
set -euo pipefail

CTL=${CAPSULECTL:?set CAPSULECTL to a capsulectl that loads the capsulectl-book plugin}
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
RESULTS=$REPO/airline-data/claude-3-7-sonnet-20250219_airline_default_gpt-4.1-2025-04-14_4trials.json
PERSON=sophia_silva_7557

work=$(mktemp -d "${TMPDIR:-/tmp}/fresh-env.XXXXXX")
# BEGIN work-dir cleanup (checked by tests/test_fresh_env_cleanup.sh)
# This run's own folder, the default log inside it included, is removed on every exit path (success, failure, INT, TERM, HUP).
# Signal the process group, as Ctrl-C does: bash runs a trap only when its current foreground command ends, so a signal to the shell alone waits for it.
# KEEP_WORK=1 keeps it and prints its path; pass LOG_FILE to keep the log without the folder.
exec 3>&2
cleanup_work() {
  local rc=$?
  trap - EXIT INT TERM HUP
  if [[ "${KEEP_WORK:-}" == 1 ]]; then
    printf 'KEEP_WORK=1: kept %s\n' "$work" >&3 || true
  else
    chmod -R u+w "$work" 2>/dev/null || true # the Go module cache is read-only
    rm -rf "$work" || printf 'cleanup: could not remove %s\n' "$work" >&3 || true
  fi
  exit "$rc"
}
trap cleanup_work EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
# END work-dir cleanup
log=${1:-$work/quickstart-guide.log}
# tee ignores INT and TERM so a signal to the process group does not close the pipe before the cleanup trap has run (a write to it would be SIGPIPE)
exec > >(trap "" INT TERM HUP; exec tee "$log") 2>&1
step() { printf '\n== %s ==\n' "$*"; }
fail() { printf 'QUICKSTART-GUIDE: FAIL -- %s\n' "$*"; exit 1; }

export HOME=$work/home XDG_CONFIG_HOME=$work/home/.config
mkdir -p "$XDG_CONFIG_HOME"
"$CTL" book case --help >/dev/null 2>&1 || fail "$CTL has no \`book case\` (capsulectl-book plugin missing or without case books)"
"$CTL" book case set seal --help >/dev/null 2>&1 || fail "$CTL has no \`book case set seal\` (the plugin predates case sets, evidencebook#1210)"
"$CTL" --version

step "step 2: the checkout's own virtualenv (the guide runs from inside the checkout; so do the profile paths)"
python3 -m venv "$work/venv" >/dev/null
"$work/venv/bin/pip" install --quiet -r "$REPO/requirements.txt"
export PATH="$work/venv/bin:$PATH"
mkdir -p "$work/w"
cd "$work/w"

step "step 3: compile the airline pack; the committed compiled/ files must not change"
# --out must be inside the repo, so this compiles in place, as the guide does, and git says whether anything changed
python3 "$REPO/scripts/pack_compile.py" compile "$REPO/packs/airline-support-outcomes/pack-source.yaml" \
  --out "$REPO/packs/airline-support-outcomes/compiled" >/dev/null
git -C "$REPO" diff --exit-code --stat -- packs/airline-support-outcomes/compiled \
  || fail "compiling the unmodified airline pack source changed its committed compiled/ files"
echo "compiled files unchanged"

step "step 6: keys, profile, store at its default window"
"$CTL" key generate --output producer.seed >producer.json
"$CTL" key generate --output checkpoint.seed >checkpoint.json
"$CTL" profile create --name tau2 --type jsonl --jsonl-path ./store \
  --namespace tau2 --log-id tau2-airline --log book --operator tau2-demo \
  --signing-key-file producer.seed --trusted-key "$(jq -r .public_key producer.json)" \
  --checkpoint-signing-key-file checkpoint.seed --checkpoint-trusted-key "$(jq -r .public_key checkpoint.json)" >/dev/null
"$CTL" store init --profile tau2 2>"$work/store-init.err" >/dev/null
grep -q "window: month" "$work/store-init.err" || fail "store init did not fix the default month window: $(cat "$work/store-init.err")"

step "step 7: backfill the 50 conversations over 2025-11 (seed 1), one case book each"
python3 "$REPO/demo/quickstart/tau2_reader.py" rows --results "$RESULTS" \
  --case-books --no-handoff --spread-month 2025-11 --seed 1 --out ./tau2 >/dev/null
"$CTL" book backfill run --profile tau2 --case-books --source ./tau2/rows.jsonl >./tau2/pass.json
n=$("$CTL" book case list --profile tau2 | jq '.cases | length')
[[ "$n" -eq 50 ]] || fail "book case list shows $n case books, not 50"
python3 "$REPO/demo/quickstart/tau2_reader.py" cases --plan ./tau2 --pass ./tau2/pass.json >/dev/null
jq -r '.conversations[] | "\(.task_id) \(.book_id)"' ./tau2/plan.json | while read -r task case; do
  "$CTL" book case publish --profile tau2 --case "$case" --request "./tau2/requests/task-$task.json" >/dev/null
done
days=$(jq -r '.conversations[].host_time[:10]' ./tau2/plan.json | sort | uniq -c | awk '{print $1}' | sort -n | tail -1)
[[ "$days" -le 3 ]] || fail "a day holds $days conversations, more than 3"
n=$("$CTL" book case list --profile tau2 --person "$PERSON" | jq '.cases | length')
[[ "$n" -eq 5 ]] || fail "$PERSON has $n case books, not 5"

CHROME=${CHROME:-}
for c in "$CHROME" "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" google-chrome chromium chrome; do
  if [[ -n "$c" ]] && command -v "$c" >/dev/null 2>&1; then CHROME=$c; break; else CHROME=; fi
done
[[ -n "$CHROME" ]] || fail "page text: NOT RUN (no Chrome; set CHROME), so this is not a pass"

# run_pack NAME SPEC CASES CASE_COUNT CARD: the guide's run_case_set.py command, then the page as Chrome draws it
run_pack() {
  local name=$1 spec=$2 cases=$3 count=$4 card=$5
  step "$name: run_case_set.py over $cases cases, mock judge"
  python3 "$REPO/scripts/run_case_set.py" --profile tau2 --spec "$spec" \
    --date "$(date -u +%F)" --generated-at "$(date -u +%FT%TZ)" \
    --holder-checkpoint-key "$(jq -r .public_key checkpoint.json)" --cases "$cases" --out "./$name" >"$work/$name.out" \
    || { tail -n 20 "$work/$name.out"; fail "$name: run_case_set.py did not build the report"; }
  jq -e '.report_build.verdict == "VALID" and .report_build.unsupported_claims == 0 and .report_build.verification == "pass"' \
    "./$name/run.json" >/dev/null || fail "$name: the page did not verify (VALID, 0 unsupported claims)"
  [[ "$(jq '.cases' "./$name/run.json")" -eq "$count" ]] || fail "$name: the run covers $(jq '.cases' "./$name/run.json") cases, not $count"
  [[ "$(jq '.judge_backend' "./$name/run.json")" == '"mock"' ]] || fail "$name: not the mock judge"
  [[ -s "./$name/report.html" ]] || fail "$name: no page handed over"
  # issue the page: seal it, then check it (the evidence verified above; this is the exact page issued)
  "$CTL" book report build --profile tau2 --bundle "./$name/work/bundle-wired.json" --card "$card" \
    --presentation "./$name/work/presentation-title.json" --holder-checkpoint-key "$(jq -r .public_key checkpoint.json)" \
    --seal --out "./$name/report-issued.html" >/dev/null || fail "$name: the sealed build failed"
  "$CTL" book report check --profile tau2 --page "./$name/report-issued.html" >"$work/$name.check" \
    || fail "$name: report check did not accept the issued page"
  jq -e '.page == "match" and .verification == "VALID"' "$work/$name.check" >/dev/null \
    || fail "$name: report check: $(cat "$work/$name.check")"
  if "$CTL" book report check --profile tau2 --page "./$name/report.html" >"$work/$name.check2" 2>/dev/null \
    && jq -e '.page == "match"' "$work/$name.check2" >/dev/null; then
    fail "$name: report check accepted the page built without the seal"
  fi
  "$CHROME" --headless=new --use-mock-keychain --password-store=basic --user-data-dir="$work/chrome-$name" \
    --disable-gpu --window-size=1280,2400 --virtual-time-budget=60000 --dump-dom "file://$work/w/$name/report-issued.html" \
    >"$work/$name.dom" 2>"$work/chrome-$name.log" || true
  [[ -s "$work/$name.dom" ]] || fail "$name: Chrome wrote no DOM for the page"
}

# page_text DOMFILE: the page's visible text
page_text() {
  python3 - "$1" <<'PYEOF'
import html, re, sys
t = open(sys.argv[1]).read()
t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", t, flags=re.S)
print(re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))))
PYEOF
}

run_pack airline "$REPO/packs/airline-support-outcomes/compiled/compiled.json" all 50 outcome
page_text "$work/airline.dom" >"$work/airline.txt"
c=$(grep -o "its conversation text is not in this copy" "$work/airline.txt" | wc -l | tr -d ' ')
[[ "$c" -eq 50 ]] || fail "airline: the page lists $c case lines, not 50"
grep -q "Could not decide" "$work/airline.txt" || fail "airline: the page has no could-not-decide tally"
grep -q "0 evaluations with an unknown result" "$work/airline.txt" || fail "airline: the page does not say how many evaluations are unknown"
grep -q "of 50" "$work/airline.txt" || fail "airline: the page does not count its 50 conversations"
echo "airline page: 50 case lines, tallies drawn"

run_pack eu "$REPO/packs/eu-ai-act-obligations/compiled/compiled.json" "person=$PERSON" 5 obligation
page_text "$work/eu.dom" >"$work/eu.txt"
c=$(grep -o "its conversation text is not in this copy" "$work/eu.txt" | wc -l | tr -d ' ')
[[ "$c" -eq 5 ]] || fail "eu: the page lists $c case lines, not 5"
grep -q "Could not be checked Not evaluable against the agent on tau2 data" "$work/eu.txt" \
  || fail "eu: the recomputed requirements do not read could-not-be-checked"
grep -q "evaluations of 38 requirements" "$work/eu.txt" || fail "eu: the page does not state the 38 requirements"
echo "eu page: 5 case lines, could-not-be-checked rows drawn"

printf '\nQUICKSTART-GUIDE: PASS (log: %s; capsulectl %s)\n' "$log" "$("$CTL" --version)"
