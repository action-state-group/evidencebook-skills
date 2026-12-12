# SPDX-License-Identifier: Apache-2.0
"""The experimental MCP Events wake (events_wake.py, #1199): off unless ARD_EVENTS_WAKE=1; when on, a client lists the one
event and polls it; the event is a pointer only (no deal or subject, ops u663); a request arrives once."""
from __future__ import annotations

import asyncio
import hashlib

import pytest

pytest.importorskip("mcp")
import mcp_types as t  # noqa: E402
from mcp.client import Client  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402
from pydantic import BaseModel, ConfigDict  # noqa: E402

import events_wake  # noqa: E402
import wire  # noqa: E402

DEAL = "deal-" + "ab" * 8


class _Any(BaseModel):
    model_config = ConfigDict(extra="allow")


class _P(t.RequestParams):
    name: str | None = None
    cursor: str | None = None


def _ask(server, method, **params):
    async def go():
        async with Client(server) as c:
            return await c.session.send_request(t.Request(method=method, params=_P(**params)), _Any), c.server_capabilities
    return asyncio.run(go())


def _server(tmp_path, monkeypatch, on=True):
    if on:
        monkeypatch.setenv(events_wake.FLAG, "1")
    else:
        monkeypatch.delenv(events_wake.FLAG, raising=False)
    return MCPServer("t", extensions=events_wake.extensions(lambda: tmp_path, "maya"))


def test_off_by_default_advertises_nothing_and_refuses_events(tmp_path, monkeypatch):
    s = _server(tmp_path, monkeypatch, on=False)
    assert events_wake.extensions(lambda: tmp_path, "maya") == []
    with pytest.raises(Exception):  # method not found
        _ask(s, "events/list")


def test_on_it_lists_the_one_event_with_poll_delivery(tmp_path, monkeypatch):
    s = _server(tmp_path, monkeypatch)
    out, caps = _ask(s, "events/list")
    assert events_wake.IDENTIFIER in caps.extensions
    [ev] = out.model_dump()["events"]
    assert ev["name"] == events_wake.EVENT and ev["delivery"] == ["poll"]
    assert "EXPERIMENTAL" in ev["description"]


def test_a_request_arrives_once_as_a_pointer_with_no_deal_or_subject(tmp_path, monkeypatch):
    s = _server(tmp_path, monkeypatch)
    first = events_wake.poll(tmp_path, "maya", None)
    assert first["events"] == [] and first["cursor"] == "0"
    dest = wire.send_json(tmp_path, "maya", DEAL, "adjrequest", {"subject": {"correlation": DEAL}, "nonce": "n"})
    got = events_wake.poll(tmp_path, "maya", first["cursor"])
    [ev] = got["events"]
    digest = "sha256:" + hashlib.sha256(dest.read_bytes()).hexdigest()
    assert ev["eventId"] == digest and ev["data"] == {"kind": "evidence_request", "request_digest": digest}
    assert DEAL not in repr(got)
    assert events_wake.poll(tmp_path, "maya", got["cursor"])["events"] == []  # not delivered again
    out, _ = _ask(s, "events/poll", name=events_wake.EVENT, cursor=first["cursor"])  # the same through the protocol
    assert [e["eventId"] for e in out.model_dump()["events"]] == [digest]


def test_poll_caps_the_batch_and_says_more_remain(tmp_path):
    for i in range(3):
        wire.send_json(tmp_path, "maya", f"deal-{i:016x}", "adjrequest", {"nonce": str(i)})
    got = events_wake.poll(tmp_path, "maya", "0", max_events=2)
    assert len(got["events"]) == 2 and got["hasMore"] is True
    rest = events_wake.poll(tmp_path, "maya", got["cursor"], max_events=2)
    assert len(rest["events"]) == 1 and rest["hasMore"] is False


def test_an_unknown_event_name_is_refused(tmp_path, monkeypatch):
    s = _server(tmp_path, monkeypatch)
    with pytest.raises(Exception):
        _ask(s, "events/poll", name="no.such.event", cursor=None)
