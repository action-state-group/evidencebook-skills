# SPDX-License-Identifier: Apache-2.0
"""EXPERIMENTAL wake spike (#1199): the window's MCP server offers the MCP Events extension
(``io.modelcontextprotocol/events``, SEP-3415) with one event, ``evidence_request.arrived``, so a client that
supports Events can learn that a request is waiting without polling a tool. Off by default: ``ARD_EVENTS_WAKE=1``
turns it on.

Only poll delivery is served (``events/list``, ``events/poll``); no Goose build subscribes to it yet (goose#13930
waits on rust-sdk#1489), so today the party's own background loop (``desktop_server.Session._rulings``) is what
answers, and this only shows what a wake would carry. The event is a pointer and nothing else: ``kind`` and
``request_digest`` (Steven, 2026-12-01: no subject or deal reference in the wake payload, ops u663). A request is
"arrived" while its file sits in the party's wire folder, so the event is stable across polls and restarts."""
from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.extension import Extension, MethodBinding
from mcp_types import RequestParams


FLAG = "ARD_EVENTS_WAKE"
IDENTIFIER = "io.modelcontextprotocol/events"
EVENT = "evidence_request.arrived"
#: The request kinds a party's folder holds for it (wire.py): today only the adjudicator's.
KINDS = ("adjrequest",)

DESCRIPTOR = {
    "name": EVENT,
    "description": "EXPERIMENTAL. An evidence request is waiting for this party. Carries a pointer only.",
    "delivery": ["poll"],
    "inputSchema": {"type": "object", "properties": {}},
    "payloadSchema": {"type": "object", "required": ["kind", "request_digest"],
                      "properties": {"kind": {"type": "string"}, "request_digest": {"type": "string"},
                                     "carriage_id": {"type": "string"}}},
}


def enabled() -> bool:
    return os.environ.get(FLAG) == "1"


def arrived(home: Path, me: str) -> list[tuple[int, dict]]:
    """Each request waiting in ``me``'s folder as (arrival time in ns, EventOccurrence), oldest first."""
    import wire  # the demo's own folders; imported here so this module loads with the MCP SDK alone
    out = []
    for kind in KINDS:
        for _deal, f in wire.pending(home, me, kind):
            data, ns = f.read_bytes(), f.stat().st_mtime_ns
            digest = "sha256:" + hashlib.sha256(data).hexdigest()
            when = datetime.fromtimestamp(ns / 1e9, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            out.append((ns, {"eventId": digest, "name": EVENT, "timestamp": when,
                             "data": {"kind": "evidence_request", "request_digest": digest}}))
    return sorted(out, key=lambda e: e[0])


def poll(home: Path, me: str, cursor: str | None, max_events: int = 50) -> dict[str, Any]:
    """``events/poll``: a ``null`` cursor starts from now (no events, a fresh cursor); otherwise the events that arrived
    after the cursor, at most ``max_events``."""
    found = arrived(home, me)
    if cursor is None:
        return {"resultType": "complete", "events": [], "cursor": str(found[-1][0] if found else 0),
                "truncated": False, "hasMore": False, "nextPollMs": 5000}
    after = [e for e in found if e[0] > int(cursor)]
    batch = after[:max_events]
    return {"resultType": "complete", "events": [e for _ns, e in batch],
            "cursor": str(batch[-1][0]) if batch else cursor, "truncated": False,
            "hasMore": len(after) > len(batch), "nextPollMs": 5000}


class _ListParams(RequestParams):
    cursor: str | None = None


class _PollParams(RequestParams):
    name: str
    arguments: dict[str, Any] | None = None
    cursor: str | None = None
    maxEvents: int | None = None


class EventsWake(Extension):
    identifier = IDENTIFIER

    def __init__(self, home_of: Any, me: str) -> None:
        self._home_of, self._me = home_of, me

    def methods(self):
        async def list_(_ctx, _params):
            return {"resultType": "complete", "events": [DESCRIPTOR]}

        async def poll_(_ctx, params):
            if params.name != EVENT:
                raise ValueError(f"no event named {params.name!r}")
            try:
                return poll(self._home_of(), self._me, params.cursor, params.maxEvents or 50)
            except ValueError as exc:  # a cursor this server did not issue
                raise ValueError(f"bad cursor: {exc}") from exc

        return (MethodBinding("events/list", _ListParams, list_), MethodBinding("events/poll", _PollParams, poll_))


def extensions(home_of: Any, me: str) -> list[Extension]:
    """The extensions a window's server is built with: none unless the flag is set."""
    return [EventsWake(home_of, me)] if enabled() else []
