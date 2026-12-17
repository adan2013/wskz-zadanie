# Architecture and decision contracts

## System boundary

FastAPI owns request validation, strategy selection and delivery. A single local Ollama daemon serves Qwen3 and Basal through different HTTP operations. The active strategy is a deployment setting. Neither the client nor the model can select a different strategy or supply an SMTP destination.

```mermaid
sequenceDiagram
    participant C as Client
    participant A as API
    participant G as Routing agent
    participant O as Ollama
    participant M as Mail module
    participant P as Mailpit
    C->>A: POST /api/v1/messages
    A->>A: Validate and create request context
    alt Qwen3
        A->>G: Route message
        G->>O: POST /api/chat with send_email
        O-->>G: message.tool_calls
        opt Invalid call and time remaining
            G->>O: One correction request
            O-->>G: Replacement tool calls
        end
        G->>G: Validate entire call list
        G->>M: Execute send_email with bound context
    else Basal
        A->>O: POST /v1/systemone with one choice question
        O-->>A: choice and confidence
        A->>A: Validate response and apply threshold
        A->>M: Submit to final department
    end
    M->>P: Single SMTP submission
    P-->>M: Accepted
    M-->>A: Internal result via active strategy
    A-->>C: 200 with request ID and accepted status
```

The diagram shows successful delivery. Invalid decisions terminate before SMTP under the [failure contract](api.md#failure-semantics).

## Ownership and invariants

| Component | Responsibility |
|---|---|
| HTTP boundary | Generate the UUID, validate the payload, enforce admission limits and map outcomes to HTTP. |
| Request context | Hold the original reply address and message immutably for one submission. No cross-request history. |
| Department catalogue | Supply the same five codes and descriptions to both models. Resolve a validated code to one fixed address. |
| Qwen agent | Advertise a single tool, validate the full call list and execute a permitted call. |
| Basal adapter | Ask one typed question, validate the answer and apply the configured policy. |
| Mail module | Accept a context and final department, enforce the single-attempt rule, build the MIME message and invoke the transport. |
| Transport | Submit to Mailpit. The evaluation harness substitutes an in-memory recorder. |

The strategy returns an internal result after the mail module finishes. It separates the model classification, final routing decision and delivery outcome. The HTTP handler builds a separate, closed response model using the [sender contract](api.md#caller-boundary). It must never trigger delivery a second time. The mail module marks the attempt as started before contacting SMTP and rejects any later attempt for the same context, including after failure.

## Technology decisions

The API uses Python 3.12, FastAPI, Pydantic 2, Uvicorn, HTTPX and the standard `email` and `smtplib` modules. A single worker enforces the local concurrency limit. Blocking SMTP operations run outside the event loop with explicit deadlines. Dependency resolution is recorded in `uv.lock`. Pytest and Ruff cover regression checks and code quality.

FastAPI [generates schemas from request models](https://fastapi.tiangolo.com/tutorial/body/). An explicit agent implementation keeps validation of every proposed tool call and the exact point of delivery visible. Both strategies use one HTTP client configuration for Ollama. A single daemon reduces deployment dependencies and lets the operator reuse cached models. One resident model at a time limits memory demand at the cost of reload latency on strategy changes.

## Qwen tool calling

Send [POST /api/chat](https://docs.ollama.com/capabilities/tool-calling) to `http://ollama:11434` using `model=qwen3:1.7b`, `stream=false`, `think=false`, `options.temperature=0`, `options.num_ctx=8192` and `options.num_predict=128`. The [request builder](../app/prompts.py) defines the running version. Zero temperature does not guarantee identical outputs.

The system message contains the [shared instruction and department descriptions](routing.md) followed by the Polish instruction below.

> Wywołaj dokładnie raz send_email z jedynym argumentem department. Nie odpowiadaj tekstem.

The [demonstrations](../app/prompts.py) cover ordinary requests, misleading context, negation, competing requests and attempts to control the tool. They use independent wording and exclude evaluation messages. Only Qwen receives these demonstrations. Each demonstration contains a user utterance, an assistant tool call and a simulated tool acknowledgement. They serve only as model input. The executor inspects **only the newly returned assistant turn**. Never execute a demonstration or replay prior submissions. The last user message contains the unmodified request text. The separate `email` field stays in the application.

The `tools` array contains exactly one function. Generate the enum from the catalogue.

```json
{
  "type": "function",
  "function": {
    "name": "send_email",
    "description": "Przekaż oryginalne zgłoszenie do jednego działu.",
    "parameters": {
      "type": "object",
      "properties": {
        "department": {
          "type": "string",
          "enum": ["human_resources", "help_desk", "it", "kadry", "other"]
        }
      },
      "required": ["department"],
      "additionalProperties": false
    }
  }
}
```

Expected response fragment for a leave request

```json
{"message":{"role":"assistant","tool_calls":[{"function":{"name":"send_email","arguments":{"department":"kadry"}}}]}}
```

1. Require a completed response. Reject a truncated generation or malformed upstream protocol. Never interpret `message.content` as an executable instruction.
2. Validate the entire `message.tool_calls` array before any side effect. Require exactly one function named `send_email` and an argument object containing only `department` with an exact catalogue code. Ignore accompanying free text. Reject unknown names, multiple calls, extra arguments, misspellings and stringified JSON.
3. For an absent or invalid call, allow one fresh request within the same 60-second budget. Reuse the initial input with the following fixed system suffix. Omit the rejected response. A second invalid call records `invalid_decision` internally and returns `502 submission_failed`. Transport failures, timeouts and completed actions do not qualify for correction.

> Poprzednia odpowiedź była nieprawidłowa. Zwróć dokładnie jedno wywołanie send_email(department) z podanej listy

4. The only supported function is bound directly to the current submission. Execute `delivery.send_email(**arguments)` and return the SMTP outcome. No further model turn is needed.

## Basal classification

Send [POST /v1/systemone](https://docs.ollama.com/capabilities/decision) to the same `http://ollama:11434` service. The [request builder](../app/prompts.py) uses the [current catalogue](../app/catalogue.py). Use the [decision GGUF import](deployment.md#basal-import) with embedded [System One metadata](https://github.com/rkinas/basal/blob/v2.8.1/docs/GGUF.md#decision-metadata-for-lm-studio-and-llama-server---systemone).

| Request field | Value |
|---|---|
| `model` | `basal-2.0-mini:q8_0` |
| `state` | Original message text |
| `questions.route.type` | `choice` |
| `questions.route.instructions` | Shared Polish instruction |
| `questions.route.criteria` | Catalogue codes mapped to their Polish descriptions |

Use a JSON serializer. Omit chat history, tools and generation options. The response includes `answers.route.choice`, `confidence` and `probabilities`. Apply the [confidence policy](routing.md#basal-confidence-threshold) after validating the response. Submit once through the mail module. No correction turn or synthetic tool call is allowed.

For the tested five-class model, `confidence` matched `max(0, (max(probabilities) - 0.20) / 0.80)` within 0.00001 on all ten development cases. This is a version-specific observation. The application reads the returned score directly. It must not synthesize a missing score or infer an accuracy guarantee from the threshold.

## Evaluation boundary

The [evaluation command](evaluation.md#execution) constructs each strategy explicitly in a one-shot container. It reuses the application catalogue, inference adapters, tool validation, confidence policy and mail construction. Only the transport changes. The Qwen tool and the Basal delivery path both reach the same in-memory recorder. The recorder verifies the envelope and counts attempts without opening an SMTP connection.

The evaluator has no public endpoint and no connection to the mail network. It cannot change the active API strategy. The live API always binds the SMTP transport. Neither request parameters nor diagnostic headers can select the recorder.

## Operator diagnostics

The operator uses `make logs` or `docker compose logs -f api` and the request ID from the receipt to locate one structured completion event and the corresponding [Mailpit message](acceptance.md#mailpit-verification). Access to the local Docker host and mailbox is assumed to be restricted to trusted operators. The PoC does not authenticate users or isolate tenants. Do not expose the stack on a public network.

The event records the request ID, strategy, model, number of decisions, first-attempt validity, final department when available, SMTP attempt count, delivery outcome, decision and total latency in milliseconds, HTTP status and internal error code. Basal events include the original choice, confidence, threshold and reason for any override. Full probability distributions belong in synthetic evaluation artifacts only.

Example operator event for a threshold override

```json
{
  "request_id": "c1bde4ce-bbed-40f3-b431-de4d4a9eb46f",
  "strategy": "basal",
  "model": "basal-2.0-mini:q8_0",
  "attempts": 1,
  "first_valid": true,
  "raw_choice": "it",
  "confidence": 0.45,
  "threshold": 0.50,
  "department": "other",
  "routing_reason": "low_confidence",
  "smtp_attempts": 1,
  "delivery_status": "accepted",
  "decision_ms": 1050,
  "total_ms": 1065,
  "http_status": 200,
  "error": null
}
```

These example timings are illustrative. Treat the event as sensitive operational data. Disable access logging of raw query strings and request headers. Never include a model payload or a transport exception verbatim in a log event.

Exclude user addresses, message bodies, prompts, model output text, arbitrary tool arguments and SMTP transcripts from operational logs. Disable request-body debugging in clients and inference services. The original message may itself contain sensitive text. The local mailbox exposes full content, so deployment is limited to synthetic inputs. The catalogue constrains recipients but cannot guarantee the correct department under hostile or ambiguous input.
