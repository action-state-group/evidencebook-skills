#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Set up the outcome report quickstart on this machine, once (RUNBOOK.md, "1. Set up, once"; evidencebook-skills#837).
#
#   f=$(mktemp) && curl -fsSL https://raw.githubusercontent.com/action-state-group/evidencebook-skills/main/demo/quickstart/setup.sh -o "$f" && /bin/bash "$f"
#   ~/outcome-report/evidencebook-skills/demo/quickstart/setup.sh
#
# It checks the tools the runbook needs, clones this repository into ~/outcome-report/evidencebook-skills (or moves an
# unchanged checkout there to the current main), installs the latest capsulectl release and its book plugin with
# install_capsulectl.sh, and makes the checkout's Python environment. Run it again at any time: it skips what is already
# done, and moves to a newer capsulectl release when one is published (it asks GitHub, so it needs the network).
#
#   QUICKSTART_DIR  the folder that holds the checkout (default ~/outcome-report)
#   QUICKSTART_REF  a commit or branch of this repository to set up instead of main (to try a change before it merges)
#
# The whole script is functions, and main runs on the last line: bash reads all of it before running any, so moving the
# checkout this file lives in cannot change the code that is running, and a download cut short runs nothing.

REPO_URL=${QUICKSTART_REPO_URL:-https://github.com/action-state-group/evidencebook-skills}  # another URL: tests only
DIR="${QUICKSTART_DIR:-$HOME/outcome-report}"
case $DIR in /*) ;; *) DIR="$PWD/$DIR" ;; esac  # the printed cd line must work from any folder
SKILLS="$DIR/evidencebook-skills"
PACKAGES=(pyyaml rfc8785 jsonschema jevals==0.1.4)  # what the runbook's scripts import (tests/quickstart_guide.sh installs the same)
CONTINUED=0

say() { printf '%s\n' "$*"; }
# repo_id <url>: host/owner/name of a git URL, so the HTTPS and SSH spellings of one repository compare equal
repo_id() {
  local u=${1%/}
  u=${u%.git}
  u=${u#*://}
  u=${u#*@}
  printf '%s\n' "${u/://}"
}
stop() {
  printf 'Set-up stopped: %s\n' "$*" >&2
  exit 1
}

# ---- What you need -------------------------------------------------------------------------------------------------
prerequisites() {
  local t
  for t in git curl jq gh python3 shasum tar; do
    command -v "$t" >/dev/null 2>&1 || stop "$t is not installed. Install it, then run this again."
  done
  # jevals 0.1.4 needs Python 3.10 or later
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1 \
    || stop "python3 is older than 3.10, which the runbook's packages need. Install a newer Python 3, then run this again."
  python3 -c 'import venv, ensurepip' >/dev/null 2>&1 \
    || stop "python3 cannot make a virtual environment (its venv module is missing). Install it, then run this again."
  gh auth status >/dev/null 2>&1 || stop "gh is not signed in to GitHub. Run: gh auth login, then run this again."
}

# ---- The checkout --------------------------------------------------------------------------------------------------
checkout_step() {
  local want head target origin
  if [ ! -e "$SKILLS" ]; then
    say "Downloading evidencebook-skills into $SKILLS ..."
    mkdir -p "$DIR" || stop "$DIR could not be made."
    git clone -q "$REPO_URL" "$SKILLS" || stop "could not download $REPO_URL. Check the network, then run this again."
  fi
  # the folder itself must be a checkout's top, not a folder inside some other checkout
  [ -e "$SKILLS/.git" ] && [ "$(cd "$SKILLS" && git rev-parse --show-toplevel 2>/dev/null)" = "$(cd "$SKILLS" && pwd -P)" ] \
    || stop "$SKILLS is there but is not a git checkout. Move it aside, then run this again."
  origin=$(git -C "$SKILLS" config --get remote.origin.url 2>/dev/null) || origin=""  # as written, not rewritten by insteadOf
  [ "$(repo_id "$origin")" = "$(repo_id "$REPO_URL")" ] \
    || stop "$SKILLS is a checkout of ${origin:-no remote}, not $REPO_URL. Move it aside, or set QUICKSTART_DIR to another folder, then run this again."
  [ -z "$(git -C "$SKILLS" status --porcelain --untracked-files=no)" ] \
    || stop "$SKILLS has changes of its own, so it was not moved. Keep them elsewhere (git -C \"$SKILLS\" stash), then run this again."
  want=${QUICKSTART_REF:-main}
  # the ref is asked of origin now (a branch where it is today, or a commit such as a PR head), never taken from what an
  # earlier fetch left behind; only a full commit id the checkout already has needs no network
  if git -C "$SKILLS" fetch -q origin "$want" 2>/dev/null; then
    target=$(git -C "$SKILLS" rev-parse -q --verify "FETCH_HEAD^{commit}") || stop "$REPO_URL has no commit $want."
  elif [[ $want =~ ^[0-9a-f]{40}$ ]] && target=$(git -C "$SKILLS" rev-parse -q --verify "$want^{commit}" 2>/dev/null); then :
  else
    stop "could not get $want from $REPO_URL: it has no such branch or commit, or the network is down."
  fi
  head=$(git -C "$SKILLS" rev-parse HEAD)
  if [ "$head" = "$target" ]; then
    say "evidencebook-skills: already at ${target:0:7}"
  else
    say "Setting evidencebook-skills to ${target:0:7} ($want) ..."
    git -C "$SKILLS" checkout -q --detach "$target" || stop "could not move $SKILLS to ${target:0:7}."
  fi
}

# ---- capsulectl, its book plugin, and the Python environment -------------------------------------------------------
capsulectl_step() {
  say "capsulectl and its book plugin ..."
  bash "$SKILLS/demo/quickstart/install_capsulectl.sh" </dev/null \
    || stop "capsulectl was not installed (the lines above say why). Fix that, then run this again."
}
venv_ready() {
  [ -x "$SKILLS/.venv/bin/python" ] && [ -r "$SKILLS/.venv/bin/activate" ] && "$SKILLS/.venv/bin/python" - "${PACKAGES[@]}" >/dev/null 2>&1 <<'PY'
import sys
from importlib.metadata import version
for p in sys.argv[1:]:
    name, _, pin = p.partition("==")
    v = version(name)
    if pin and v != pin:
        sys.exit(1)
PY
}
venv_step() {
  say "The checkout's Python environment (.venv) ..."
  if venv_ready; then say "  already made"; return 0; fi
  # a venv cut short (python there, pip or activate not) is made again
  { [ -r "$SKILLS/.venv/bin/activate" ] && "$SKILLS/.venv/bin/python" -m pip --version >/dev/null 2>&1; } \
    || python3 -m venv --clear "$SKILLS/.venv" \
    || stop "the Python environment could not be made in $SKILLS/.venv."
  PIP_DISABLE_PIP_VERSION_CHECK=1 "$SKILLS/.venv/bin/python" -m pip install --quiet "${PACKAGES[@]}" \
    || stop "the Python packages did not install into $SKILLS/.venv (the lines above say why)."
  venv_ready || stop "the Python environment in $SKILLS/.venv is missing a package after the install."
}

main() {
  set -euo pipefail
  local arg
  for arg in ${1+"$@"}; do
    case "$arg" in
      --continue) CONTINUED=1 ;;  # set by this script when it hands over to the checkout's copy
      -h|--help) say "Sets up the outcome report quickstart (demo/quickstart/RUNBOOK.md, \"1. Set up, once\"). Run it again at any time: it skips what is done."
                 say "  QUICKSTART_DIR=<folder>  hold the checkout there instead of ~/outcome-report"
                 say "  QUICKSTART_REF=<ref>     set up that commit or branch of evidencebook-skills instead of main"; return 0 ;;
      *) stop "unknown option $arg (there are none; see --help)." ;;
    esac
  done
  prerequisites
  if [ "$CONTINUED" = 0 ]; then
    checkout_step
    # The checkout's own copy of this script does the rest, as of the commit just checked out.
    exec /bin/bash "$SKILLS/demo/quickstart/setup.sh" --continue
  fi
  capsulectl_step
  venv_step
  say ""
  say "Set-up is done at evidencebook-skills $(git -C "$SKILLS" rev-parse --short=7 HEAD), $("$HOME/.local/bin/capsulectl" --version)."
  say "Next, in this terminal and in every new one you use for the runbook, type these two lines:"
  say ""
  # activate first (it resets PATH when a venv was already active), then put the venv ahead of ~/.local/bin
  say "  cd $(printf '%q' "$SKILLS") && . .venv/bin/activate"
  say "  export PATH=\"\$VIRTUAL_ENV/bin:\$HOME/.local/bin:\$PATH\""
}

main ${1+"$@"}
exit
