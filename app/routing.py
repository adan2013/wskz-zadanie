"""One decision budget, then at most one delivery."""

from dataclasses import dataclass
from time import monotonic

import httpx

from app.catalogue import RECIPIENTS
from app.mail import Delivery, DeliveryError
from app.prompts import chat_request, choice_request


@dataclass
class Result:
    attempts: int = 0
    first_valid: bool = False
    department: str | None = None
    raw_choice: str | None = None
    confidence: float | None = None
    routing_reason: str | None = None
    decision_ms: float = 0
    error: str | None = None


def ask(client, path, payload, deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    response = client.post(path, json=payload, timeout=remaining).raise_for_status()
    data = response.json()
    if monotonic() > deadline:
        raise TimeoutError
    if not isinstance(data, dict):
        raise ValueError("Malformed response")
    return data


def tool_arguments(calls) -> dict | None:
    """Accept exactly one send_email call and only its declared argument."""
    if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict):
        return None
    function = calls[0].get("function")
    if not isinstance(function, dict) or function.get("name") != "send_email":
        return None
    args = function.get("arguments")
    if not isinstance(args, dict) or set(args) != {"department"}:
        return None
    code = args["department"]
    if isinstance(code, str) and code in RECIPIENTS:
        return args
    return None


def qwen(client, text, result, deadline):
    for correction in (False, True):
        result.attempts += 1
        data = ask(client, "/api/chat", chat_request(text, correction), deadline)
        message = data.get("message")
        if (
            data.get("done") is not True
            or data.get("done_reason") not in ("stop", None)
            or not isinstance(message, dict)
            or message.get("role") != "assistant"
        ):
            raise ValueError("Incomplete chat response")

        arguments = tool_arguments(message.get("tool_calls"))
        if arguments is not None:
            result.first_valid = not correction
            result.department = arguments["department"]
            return arguments
    result.error = "invalid_decision"


def basal(client, text, result, deadline, threshold):
    result.attempts = 1
    data = ask(client, "/v1/systemone", choice_request(text), deadline)
    match data:
        case {"answers": {"route": {"choice": str(code), "confidence": score}}}:
            if code in RECIPIENTS and type(score) in (float, int) and 0 <= score <= 1:
                result.first_valid = True
                result.raw_choice = code
                result.confidence = score
                override = code != "other" and score < threshold
                result.department = "other" if override else code
                result.routing_reason = "low_confidence" if override else "model_choice"
                return
    result.error = "invalid_decision"


def route(
    client: httpx.Client,
    delivery: Delivery,
    mode: str,
    threshold: float | None,
    *,
    budget: float = 60,
    result: Result | None = None,
) -> Result:
    if result is None:
        result = Result()
    arguments = None
    start = monotonic()
    try:
        if mode == "qwen":
            arguments = qwen(client, delivery.message, result, start + budget)
        elif mode == "basal" and threshold is not None:
            basal(client, delivery.message, result, start + budget, threshold)
        else:
            raise ValueError("Invalid routing configuration")
    except (TimeoutError, httpx.TimeoutException):
        result.error = "decision_timeout"
    except httpx.HTTPStatusError as exc:
        result.error = "not_ready" if exc.response.status_code in (404, 429, 503) else "model_error"
    except httpx.ConnectError:
        result.error = "not_ready"
    except (httpx.HTTPError, ValueError):
        result.error = "model_error"
    result.decision_ms = round((monotonic() - start) * 1000, 2)

    if result.error:
        return result

    try:
        if mode == "qwen":
            # The only registered tool is bound to the original validated submission.
            delivery.send_email(**arguments)
        else:
            delivery.send_email(result.department)
    except DeliveryError as exc:
        result.error = str(exc)
    return result
