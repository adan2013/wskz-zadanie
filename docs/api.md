# HTTP and email contract

The [OpenAPI document](openapi.yaml) defines the public operations and payloads for both strategies. The application owns the recipient address, sender identity and message headers. Clients supply only the reply address and message text.

## Caller boundary

The [source brief](../TASK.md) requires verification of the destination in the captured email. It does not specify whether callers are employees or external users. Treat submission as an untrusted interface. A supplied reply address conveys no authority to inspect internal decisions.

The API constructs a dedicated response object from an explicit field list. Never serialize the internal routing result into the response. Apply the same rule to HTTP headers, validation failures, unexpected errors and generated Swagger schemas. The public contract contains no department list, recipient addresses, strategy, model, tools, scores, thresholds or timing data.

Only the operator can select a strategy through deployment configuration. Additional body properties such as `strategy` and `debug` fail validation. Query parameters and headers cannot enable diagnostics or override routing. There is no public lookup by request ID. The ID is for correlation only. See [operator diagnostics](architecture.md#operator-diagnostics).

## Submission

```bash
curl -i http://127.0.0.1:8000/api/v1/messages \
  -H 'Content-Type: application/json' \
  --data '{"email":"jan.nowak@example.com","message":"Nie działa mi komputer"}'
```

Expected response after Mailpit accepts the message over SMTP

```http
HTTP/1.1 200 OK
Content-Type: application/json

{"request_id":"6ac8a738-56cf-4e8d-a6aa-61b92faf8925","status":"accepted"}
```

The server assigns a UUID v4 before validation. HTTP 200 confirms SMTP acceptance only. Each POST is independent. Repeating the same payload creates a new request ID and can deliver a second message. The service has no durable deduplication store.

The subject, `To` and SMTP envelope must agree on the final department. For example, a Basal choice of `it` with confidence 0.45 at threshold 0.50 results in one email to `other@example.com`. The sender receives the same success format for direct and fallback decisions.

| Endpoint | Contract |
|---|---|
| `GET /api/v1/docs` | Swagger UI with an executable example |
| `GET /api/v1/openapi.json` | Generated FastAPI schema matching the published contract |
| `GET /health/live` | `200 {"status":"alive"}` while the API process responds |
| `GET /health/ready` | `200 {"status":"ready"}` or `503 {"status":"not_ready"}` under the [readiness rules](deployment.md#readiness-and-recovery) |

## Validation and admission

1. Require `application/json`, optionally with `charset=utf-8`. Reject missing or unsupported media types with 415. An empty body, malformed JSON, non-object value, missing or additional field, null or non-string field is a 422. Disable type coercion.
2. Require one syntactically valid ASCII mailbox of at most 254 characters. Reject display names, address lists, angle brackets, whitespace and control characters including CR and LF before normalization. Validate without DNS checks. Preserve the submitted address, including case and plus tags such as `Jan+test@Example.com`.
3. Accept 1–2,000 Unicode code points in `message`, including at least one non-whitespace character. Reject invalid Unicode and NUL. Preserve leading and trailing spaces, Polish characters, emoji and multiline text. Header-like text in the body remains data. A character limit cannot guarantee that the model input fits its context window.
4. Admit one valid submission at a time across inference and delivery. A concurrent submission receives `503 service_unavailable` immediately. Release the slot on all exit paths. Keep health checks responsive. Reject unavailable dependencies before starting work where possible.

## Failure semantics

```json
{"request_id":"6ac8a738-56cf-4e8d-a6aa-61b92faf8925","code":"submission_failed"}
```

| HTTP | Sender code | Internal reason | Condition and effect |
|---|---|---|---|
| 415 | `unsupported_media_type` | `unsupported_media_type` | Wrong media type. No inference or delivery. |
| 422 | `invalid_request` | `invalid_request` | Invalid request. No inference or delivery. |
| 503 | `service_unavailable` | `busy` | Submission slot occupied. No processing started. |
| 503 | `service_unavailable` | `not_ready` | Startup incomplete, model unavailable or overloaded, or SMTP unavailable before data transfer. No message submitted. |
| 504 | `request_timeout` | `decision_timeout` | Decision deadline elapsed, including any correction. No delivery. |
| 502 | `submission_failed` | `model_error` | Other upstream HTTP failure, malformed protocol response, context overflow or detected truncation. No delivery. |
| 502 | `submission_failed` | `invalid_decision` | Decoded response failed the [strategy contract](architecture.md) after any allowed correction. No delivery. |
| 502 | `submission_failed` | `smtp_rejected` | SMTP explicitly rejected the submission. Do not retry. |
| 502 | `delivery_unknown` | `delivery_unknown` | Connection lost or timeout after data transfer began without a definitive result. The operator must check Mailpit before resubmission. |
| 500 | `internal_error` | `internal_error` | Unexpected application error. Check Mailpit before another attempt. |

For `delivery_unknown` the sender should retain the request ID and avoid resubmission until the outcome has been checked. The public error distinguishes this case because a duplicate is possible. Only operator logs identify the failure stage.

The decision budget is 60 seconds total. SMTP has a separate 10-second budget. Measure elapsed time with a monotonic clock. Disable automatic submission retries in the application and transport. Client cancellation cannot recall an accepted message. A failed connection close after positive acknowledgement of the data does not invalidate success.

Custom FastAPI error handlers return only the request ID and code. Suppress input values, server traces, model responses and default validation details.

## Email invariants

| Field | Required value |
|---|---|
| Transport | `mailpit:1025` on the internal network, no external relay |
| Envelope | `MAIL FROM` set to `router@example.com` and exactly one `RCPT TO` from the [catalogue](routing.md) |
| `From` | `router@example.com` |
| `To` | One mailbox matching the envelope recipient |
| `Reply-To` | Original validated `email`, exactly once |
| `Message-ID` | `<6ac8a738-56cf-4e8d-a6aa-61b92faf8925@router.example.com>` for the example UUID |
| `Subject` | `[WSKZ] help_desk` for the example department |
| Body | Single UTF-8 `text/plain` part containing the original message. No summary, footer, HTML, attachments or additional recipients. |

Construct MIME with `EmailMessage`. Do not set `Cc`, `Bcc` or diagnostic headers such as `X-Routing-Confidence`. Use the existing `Message-ID` for correlation. To compare decoded text, normalize CRLF and CR to LF on both sides. Allow one library-added final LF only when the source has none. Preserve all original spaces and blank lines.
