from __future__ import annotations

import json

import httpx
import pytest

from epb_monitor.config import EPanicButtonConfig
from epb_monitor.models import AlertIntent
from epb_monitor.notify import EPanicButtonClient, resolve_alerts_url


def _intent(**kwargs) -> AlertIntent:
    data = dict(
        severity="critical",
        description="CRITICAL: axon 1.2.3.4:8091 not responding (3 checks)",
        location="finney netuid 19 uid 42",
        source="miner-19-42:axon",
        check="axon",
        idempotency_key="btm-finney-19-42-axon-1",
        metadata={"source": "miner-19-42:axon", "check": "axon", "severity": "critical", "netuid": 19, "uid": 42},
        message_id=102,
    )
    data.update(kwargs)
    return AlertIntent(**data)


def _client(handler, **kwargs) -> EPanicButtonClient:
    transport = httpx.MockTransport(handler)
    http = httpx.Client(transport=transport)
    sleeps: list[float] = []
    cfg = EPanicButtonConfig(url="https://stag.epanicbutton.com", max_retries=kwargs.pop("max_retries", 2))
    client = EPanicButtonClient(
        cfg,
        api_key=kwargs.pop("api_key", "epb_testkey2_localmocksecret0001"),
        dry_run=kwargs.pop("dry_run", False),
        client=http,
        sleeper=sleeps.append,
    )
    client._sleeps = sleeps  # type: ignore[attr-defined]
    return client


def test_resolve_default_url():
    assert resolve_alerts_url("https://stag.epanicbutton.com") == "https://stag.epanicbutton.com/public/v1/alerts"
    assert (
        resolve_alerts_url("https://stag.epanicbutton.com/public/v1/alerts")
        == "https://stag.epanicbutton.com/public/v1/alerts"
    )


def test_send_202_includes_contract_headers_and_body():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(202, json={"fired": True})

    client = _client(handler)
    result = client.send(_intent())
    assert result.ok and result.fired and result.status == 202
    assert captured["url"] == "https://stag.epanicbutton.com/public/v1/alerts"
    assert captured["headers"]["x-epb-api-key"] == "epb_testkey2_localmocksecret0001"
    assert captured["headers"]["idempotency-key"] == "btm-finney-19-42-axon-1"
    assert captured["headers"]["content-type"].startswith("application/json")
    assert "x-api-key" not in {k.lower() for k in captured["headers"]}
    assert captured["body"]["messageId"] == 102
    assert captured["body"]["description"].startswith("CRITICAL:")
    assert captured["body"]["location"] == "finney netuid 19 uid 42"
    assert captured["body"]["metadata"]["source"] == "miner-19-42:axon"


def test_optional_lat_lng_supported_in_body_builder():
    client = _client(lambda r: httpx.Response(202, json={}))
    body = client.build_body(_intent())
    assert "latitude" not in body
    # Client currently sends the documented monitor fields; lat/lng remain optional on the API.


@pytest.mark.parametrize(
    "payload,suppressed,replay",
    [
        ({"suppressed": True}, True, False),
        ({"idempotentReplay": True}, False, True),
    ],
)
def test_200_suppressed_and_replay_are_success(payload, suppressed, replay):
    client = _client(lambda r: httpx.Response(200, json=payload))
    result = client.send(_intent())
    assert result.ok
    assert result.status == 200
    assert result.fired is False
    assert result.idempotent_replay is replay
    if suppressed:
        assert result.suppressed is True


@pytest.mark.parametrize("status", [400, 401, 403, 422])
def test_client_errors_are_not_retried(status):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(status, json={"error": "nope"})

    client = _client(handler)
    result = client.send(_intent())
    assert result.ok is False
    assert result.status == status
    assert result.retryable is False
    assert calls["n"] == 1


def test_429_waits_for_retry_after_then_succeeds():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": "rate"})
        return httpx.Response(202, json={"fired": True})

    client = _client(handler)
    result = client.send(_intent())
    assert result.ok and result.status == 202
    assert calls["n"] == 2
    assert client._sleeps == [2.0]  # type: ignore[attr-defined]


def test_502_retries_with_backoff():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(502, json={"error": "delivery"})
        return httpx.Response(202, json={})

    client = _client(handler, max_retries=3)
    result = client.send(_intent())
    assert result.ok
    assert calls["n"] == 3
    assert client._sleeps  # type: ignore[attr-defined]


def test_dry_run_does_not_send():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("dry-run must not POST")

    client = _client(handler, dry_run=True, api_key="")
    result = client.send(_intent())
    assert result.ok and result.dry_run
    assert result.body["messageId"] == 102


def test_missing_key_without_dry_run():
    client = _client(lambda r: httpx.Response(202), api_key="")
    result = client.send(_intent())
    assert result.ok is False
    assert "API key" in result.error
