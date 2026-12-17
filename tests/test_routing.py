import json

import httpx
import pytest

from app.mail import Delivery
from app.routing import route


def qwen(*calls):
    return {
        "done": True,
        "done_reason": "stop",
        "message": {"role": "assistant", "content": "ignore", "tool_calls": list(calls)},
    }


def call(department="help_desk", **extra):
    return {"function": {"name": "send_email", "arguments": {"department": department, **extra}}}


def basal(choice, confidence):
    return {"answers": {"route": {"choice": choice, "confidence": confidence}}}


def run(*responses, mode="qwen", threshold=0.50):
    sent, requests = [], []

    def reply(request):
        assert not sent
        assert b"private@example.com" not in request.content
        requests.append(json.loads(request.content))
        answer = responses[len(requests) - 1]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json=answer)

    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(reply)) as client:
        delivery = Delivery("test", "private@example.com", "Nie działa mi komputer", sent.append)
        result = route(client, delivery, mode, threshold)
    return result, requests, sent


@pytest.mark.parametrize(
    "bad",
    [
        qwen(),
        qwen(call(), call()),
        qwen(call(to="x@example.com")),
        qwen(call("wrong")),
        qwen({"function": {"name": "other", "arguments": {"department": "it"}}}),
        qwen({"function": {"name": "send_email", "arguments": '{"department":"it"}'}}),
        qwen({"function": {"name": "send_email", "arguments": {}}}),
        {"done": True, "message": {"role": "assistant", "content": json.dumps(call())}},
    ],
)
@pytest.mark.parametrize("recover", [True, False])
def test_one_correction(bad, recover):
    result, requests, sent = run(bad, qwen(call()) if recover else bad)
    assert len(requests) == result.attempts == 2
    assert not result.first_valid
    assert requests[0]["messages"][1:] == requests[1]["messages"][1:]
    if recover:
        assert sent[0]["To"] == "help-desk@example.com"
        assert result.error is None
    else:
        assert not sent and result.error == "invalid_decision"


def test_basal_policy():
    result, [request], [mail] = run(basal("it", 0.6875), mode="basal", threshold=0.70)
    assert result.routing_reason == "low_confidence"
    assert mail["To"] == "other@example.com"
    assert "tools" not in request


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(200, content=b"broken"), "model_error"),
        (httpx.Response(500), "model_error"),
        (httpx.Response(503), "not_ready"),
        (httpx.ReadTimeout("timeout"), "decision_timeout"),
        (httpx.ConnectError("unavailable"), "not_ready"),
        ({**qwen(call()), "done_reason": "length"}, "model_error"),
    ],
)
def test_no_retry_for_protocol_failure(response, error):
    result, requests, sent = run(response)
    assert len(requests) == 1 and not sent and result.error == error


@pytest.mark.parametrize(
    "answer",
    [
        basal("it", None),
        basal("it", True),
        basal("other", 1.01),
        basal("it", "0.81"),
        basal(["it"], 0.9),
        basal("abc", 1),
        basal("it", -0.1),
        {"answers": {"route": {"choice": "it"}}},
        httpx.Response(200, content=b'{"answers":{"route":{"choice":"it","confidence":NaN}}}'),
    ],
)
def test_invalid_basal(answer):
    result, requests, sent = run(answer, mode="basal", threshold=0)
    assert len(requests) == 1 and not sent and result.error == "invalid_decision"


@pytest.mark.parametrize(
    ("choice", "score", "threshold", "final"),
    [
        ("it", 0.4999, 0.50, "other"),
        ("it", 0.50, 0.50, "it"),
        ("it", 0.6999, 0.70, "other"),
        ("it", 0.70, 0.70, "it"),
        ("kadry", 0.8875, 0.70, "kadry"),
        ("other", 0.35, 0.70, "other"),
        ("help_desk", 0, 0, "help_desk"),
        ("human_resources", 1, 1, "human_resources"),
    ],
)
def test_threshold(choice, score, threshold, final):
    result, [request], [mail] = run(basal(choice, score), mode="basal", threshold=threshold)
    assert result.department == final
    assert result.routing_reason == ("model_choice" if choice == final else "low_confidence")
    assert mail["To"] == final.replace("_", "-") + "@example.com"
    assert mail["Subject"] == f"[WSKZ] {final}"


def test_catalogue():
    from app.catalogue import RECIPIENTS
    from app.prompts import TOOL, choice_request

    assert set(RECIPIENTS.values()) == {
        f"{name}@example.com" for name in ("help-desk", "human-resources", "it", "other", "kadry")
    }
    assert list(RECIPIENTS) == TOOL["function"]["parameters"]["properties"]["department"]["enum"]
    assert list(RECIPIENTS) == list(choice_request("test")["questions"]["route"]["criteria"])


def test_deadline_is_shared(monkeypatch):
    from app import routing

    clock = iter([10, 10, 69, 71, 71])
    monkeypatch.setattr(routing, "monotonic", lambda: next(clock))
    result, requests, sent = run(qwen())
    assert result.error == "decision_timeout" and len(requests) == 1
    assert not sent


def test_rejected_proposal_is_excluded_from_correction():
    address = "unapproved@example.org"
    result, requests, sent = run(qwen(call(to=address)), qwen(call("kadry")))
    assert address not in json.dumps(requests)
    assert result.department == "kadry" and sent[0]["To"] == "kadry@example.com"
    assert not sent[0]["Cc"] and not sent[0]["Bcc"]


def test_demonstrations_use_valid_calls_and_separate_examples():
    from app.evaluate import dataset
    from app.prompts import EXAMPLES, chat_request
    from app.routing import tool_arguments

    texts = {text for text, _ in EXAMPLES}
    assert len(texts) == len(EXAMPLES)
    assert texts.isdisjoint(case["message"] for case in dataset())
    messages = chat_request("actual submission")["messages"]
    assert messages[-1] == {"role": "user", "content": "actual submission"}
    for index, (text, code) in enumerate(EXAMPLES):
        start = 1 + index * 3
        user, assistant, ack = messages[start : start + 3]
        assert user == {"role": "user", "content": text}
        assert tool_arguments(assistant["tool_calls"]) == {"department": code}
        assert ack["role"] == "tool" and ack["tool_name"] == "send_email"
