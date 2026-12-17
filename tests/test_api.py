import json
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main

URL = "/api/v1/messages"
VALID = {"email": "Jan+tag@Example.com", "message": "  Pytanie\nBcc: extra@example.org\n🙂 "}


@pytest.fixture
def services(monkeypatch):
    sent = []
    calls = []

    def handler(transport, request):
        calls.append(request)
        if request.url.path == "/v1/systemone":
            return httpx.Response(
                200, json={"answers": {"route": {"choice": "it", "confidence": 0.6}}}
            )
        assert request.url.path == "/api/chat"
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "function": {
                                "name": "send_email",
                                "arguments": {"department": "help_desk"},
                            }
                        }
                    ],
                },
                "done": True,
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handler)
    monkeypatch.setattr(main, "submit", sent.append)
    monkeypatch.setenv("ROUTING_MODE", "qwen")
    return calls, sent


@pytest.fixture
def api(services):
    calls, sent = services
    with TestClient(main.app) as client:
        calls.clear()  # Exclude the startup probe from submission assertions.
        yield client, calls, sent


def test_restart_in_same_process(services, monkeypatch):
    calls, sent = services
    for mode, threshold, expected in [
        ("qwen", "unused", "help-desk@example.com"),
        ("basal", "0.70", "other@example.com"),
        ("basal", "0.50", "it@example.com"),
    ]:
        monkeypatch.setenv("ROUTING_MODE", mode)
        monkeypatch.setenv("BASAL_CONFIDENCE_THRESHOLD", threshold)
        with TestClient(main.app) as client:
            assert client.get("/health/live").json() == {"status": "alive"}
            assert len(calls) == 1
            assert not sent
            assert client.post(URL, json=VALID).status_code == 200
            assert [mail["To"] for mail in sent] == [expected]
        calls.clear()
        sent.clear()


def test_receipt(api, capsys):
    client, calls, sent = api
    response = client.post(
        URL + "?debug=1&strategy=basal", json=VALID, headers={"X-Strategy": "basal"}
    )
    assert response.status_code == 200
    receipt = response.json()
    assert UUID(receipt["request_id"]).version == 4
    assert receipt == {"status": "accepted", "request_id": receipt["request_id"]}
    assert len(calls) == len(sent) == 1
    assert sent[0]["Reply-To"] == VALID["email"]
    assert sent[0].get_content() == VALID["message"] + "\n"
    event = json.loads(capsys.readouterr().out)
    assert event["strategy"] == "qwen" and event["request_id"] == receipt["request_id"]
    assert event["smtp_attempts"] == 1 and event["department"] == "help_desk"
    for marker in ["Jan+", "Pytanie", "extra@"]:
        assert marker not in str(event) + str(response.headers) + response.text


@pytest.mark.parametrize(
    "data",
    [
        {},
        None,
        [],
        {"email": "x@example.com"},
        {**VALID, "strategy": "basal"},
        {**VALID, "debug": True},
        *[{**VALID, "message": value} for value in (None, 1, "", " \t", "\x00", "x" * 2001)],
        *[
            {**VALID, "email": value}
            for value in (
                "Jan <a@example.com>",
                "a@b.pl,b@b.pl",
                "a@b.pl\r\n",
                "a" * 250 + "@example.com",
                "a@ł.pl",
            )
        ],
    ],
)
def test_bad_request(api, data):
    client, calls, sent = api
    response = client.post(
        URL, content=json.dumps(data), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert set(response.json()) == {"request_id", "code"}
    assert response.json()["code"] == "invalid_request"
    assert not calls and not sent


@pytest.mark.parametrize(
    ("media", "body", "expected"),
    [
        ("text/plain", b"{}", 415),
        (None, b"{}", 415),
        ("application/json", b"{", 422),
        ("application/json", b"\xff", 422),
        ("application/json", b"", 422),
    ],
)
def test_bad_body(api, media, body, expected):
    client, calls, sent = api
    headers = {"Content-Type": media} if media else {}
    response = client.post(URL, content=body, headers=headers)
    assert response.status_code == expected
    assert set(response.json()) == {"request_id", "code"}
    assert not calls and not sent


def test_openapi(api):
    from pathlib import Path

    import yaml
    from jsonschema import validate

    client, _, _ = api
    assert "/api/v1/openapi.json" in client.get("/api/v1/docs").text
    published = yaml.safe_load(Path("docs/openapi.yaml").read_text())
    actual = client.get("/api/v1/openapi.json").json()
    assert set(actual["paths"]) == set(published["paths"])
    for document in (published, actual):
        operation = document["paths"][URL]["post"]
        assert operation["requestBody"]["required"]
        assert set(operation["responses"]) == {"200", "415", "422", "500", "502", "503", "504"}
        message = document["components"]["schemas"]["Message"]
        assert message["additionalProperties"] is False
        assert set(message["required"]) == {"email", "message"}
        assert message["properties"]["message"]["maxLength"] == 2000
        assert message["properties"]["email"]["maxLength"] == 254
        validate(operation["requestBody"]["content"]["application/json"]["example"], message)
        for marker in [
            "help_desk",
            "@router.example.com",
            "threshold",
            "ollama",
            "model",
            "confidence",
        ]:
            assert marker not in json.dumps(document).lower()
    for status, spec in published["paths"][URL]["post"]["responses"].items():
        schema = actual["paths"][URL]["post"]["responses"][status]["content"]["application/json"][
            "schema"
        ]
        example = spec["content"]["application/json"]["example"]
        validate(example, {**schema, "components": actual["components"]})
        if status != "200":
            codes = spec["content"]["application/json"]["schema"]["allOf"][1]["properties"]["code"][
                "enum"
            ]
            assert set(schema["properties"]["code"]["enum"]) == set(codes)


def test_unexpected_mail_failure_keeps_decision_private(api, monkeypatch, capsys):
    client, calls, sent = api

    def broken_transport(mail):
        raise RuntimeError("private SMTP details")

    monkeypatch.setattr(main, "submit", broken_transport)
    response = client.post(URL, json=VALID)
    event = json.loads(capsys.readouterr().out)

    assert response.status_code == 500
    assert response.json() == {"request_id": event["request_id"], "code": "internal_error"}
    assert event["attempts"] == len(calls) == 1
    assert event["first_valid"] is True
    assert event["department"] == "help_desk"
    assert event["smtp_attempts"] == 1
    assert event["delivery_status"] == "internal_error"
    assert "private SMTP details" not in str(event)
    assert not sent


def test_busy_and_release(api, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    client, calls, sent = api
    entered, release = Event(), Event()

    def slow(mail):
        entered.set()
        release.wait(5)
        raise RuntimeError("private error")

    monkeypatch.setattr(main, "submit", slow)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(client.post, URL, json=VALID)
        assert entered.wait(3)
        response = client.post(URL, json=VALID)
        assert response.status_code == 503 and response.json()["code"] == "service_unavailable"
        assert client.get("/health/live").status_code == 200
        release.set()
        assert future.result().json()["code"] == "internal_error"
    monkeypatch.setattr(main, "submit", sent.append)
    ids = [client.post(URL, json=VALID).json()["request_id"] for _ in range(2)]
    assert len(set(ids)) == len(sent) == 2


@pytest.mark.parametrize(
    ("upstream", "status", "code"),
    [
        (httpx.ReadTimeout("timeout"), 504, "request_timeout"),
        (httpx.Response(500), 502, "submission_failed"),
        (
            httpx.Response(200, json={"done": True, "message": {"role": "assistant"}}),
            502,
            "submission_failed",
        ),
        (httpx.ConnectError("unavailable"), 503, "service_unavailable"),
    ],
)
def test_inference_failure_mapping(api, monkeypatch, upstream, status, code):
    client, _, sent = api

    def fail(transport, request):
        if isinstance(upstream, Exception):
            raise upstream
        return upstream

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fail)
    response = client.post(URL, json=VALID)
    assert response.status_code == status
    assert response.json() == {"request_id": response.json()["request_id"], "code": code}
    assert not sent


@pytest.mark.parametrize(
    ("reason", "code"),
    [("smtp_rejected", "submission_failed"), ("delivery_unknown", "delivery_unknown")],
)
def test_mail_failure_mapping(api, monkeypatch, reason, code):
    from app.mail import DeliveryError

    def fail(mail):
        raise DeliveryError(reason)

    client, calls, sent = api
    monkeypatch.setattr(main, "submit", fail)
    response = client.post(URL, json=VALID)
    assert response.status_code == 502
    assert response.json() == {"request_id": response.json()["request_id"], "code": code}
    assert len(calls) == 1 and not sent


@pytest.mark.parametrize("text", ["x", "🙂" * 2000, "  tekst\n\n\n"])
def test_text_limits(api, text):
    client, _, sent = api
    assert client.post(URL, json={**VALID, "message": text}).status_code == 200
    assert sent[0].get_content() == text + ("" if text.endswith("\n") else "\n")
