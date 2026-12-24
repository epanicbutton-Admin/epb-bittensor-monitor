from __future__ import annotations

import httpx

from epb_monitor.chain import tcp_probe
from epb_monitor.config import EPanicButtonConfig, WebhookConfig
from epb_monitor.models import AlertIntent
from epb_monitor.notify import EPanicButtonClient
from epb_monitor.sinks.webhook import WebhookSink


def _intent() -> AlertIntent:
    return AlertIntent(
        severity="warning",
        description="WARNING: test",
        location="finney",
        source="miner-19-42:http",
        check="http",
        idempotency_key="btm-test",
        metadata={"source": "miner-19-42:http"},
        message_id=103,
    )


def test_webhook_sink_posts_payload():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = request.content
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    sink = WebhookSink(WebhookConfig(url="https://example.test/hook"), client=client)
    assert sink.send(_intent()) is True
    assert b"WARNING" in captured["json"]


def test_webhook_sink_handles_http_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    sink = WebhookSink(WebhookConfig(url="https://example.test/hook"), client=client)
    assert sink.send(_intent()) is False


def test_notify_network_error_retries():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("boom")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = EPanicButtonClient(
        EPanicButtonConfig(max_retries=1),
        api_key="epb_x",
        client=http,
        sleeper=lambda s: None,
    )
    result = client.send(_intent())
    assert result.ok is False
    assert calls["n"] == 2


def test_tcp_probe_localhost_closed_port():
    result = tcp_probe("127.0.0.1", 1, timeout=0.2)
    assert result.ok is False
