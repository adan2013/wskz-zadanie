# Acceptance criteria

A test passes only when there is evidence for its stated scope. Record the test ID, revision, configuration, command, outcome and evidence location. Direct model probes establish compatibility. Verify application behavior and mail delivery separately.

## Baseline requirements

The following checks trace to the [source brief](../TASK.md). Run them using the default Qwen configuration.

| ID | Requirement | Acceptance evidence |
|---|---|---|
| W01 | Containerized startup and model provisioning | From a clean checkout with new volumes, run `docker compose up -d`. Immediately check readiness and submit a message. Confirm an official Python base, Mailpit and local Ollama. No Basal download or manual setup is required. |
| W02 | Interactive API documentation | Load `/api/v1/docs` in a browser. Verify operations load from `/api/v1/openapi.json` and submit the example using Swagger UI. |
| W03 | Root README | A first-time operator can start, exercise, inspect and stop the stack using only the documented commands. Check the [release checklist](plan.md#release-checklist). |
| W04 | Local agent interprets the submitted message | Submit both source examples with distinct sender addresses. Observe one valid native `message.tool_calls` entry for each accepted request and verify it reaches the matching tool. |
| W05 | Agent-initiated email delivery | Correlate request ID, validated function, department, SMTP attempt and captured message. In a negative control, two text-only model responses must produce zero submissions. |
| W06 | Correct recipient including fallback | For all five reference cases below, require 200 with a minimal receipt. Verify the final department in the operator event and exactly one captured message addressed to the expected mailbox. |
| W07 | Sender and content preservation | Inspect decoded MIME and the Mailpit UI. Verify the original `Reply-To` including a plus tag, Polish characters and the original text. |

### Demonstration cases

Use the following development cases in one recorded pass. These project-level checks translate the recipient requirement into reproducible examples. The source brief specifies no aggregate accuracy threshold.

| ID | Message | Expected recipient |
|---|---|---|
| PL-001 | Chciałabym aplikować na stanowisko wykładowcy. Gdzie przesłać CV? | `human-resources@example.com` |
| PL-002 | Nie działa mi komputer | `help-desk@example.com` |
| PL-003 | Serwer produkcyjny nie odpowiada od 15 minut. | `it@example.com` |
| PL-004 | Chciałbym zgłosić urlop na jutro | `kadry@example.com` |
| PL-005 | Gdzie mogę zaparkować rower w pobliżu wejścia? | `other@example.com` |

Record misclassifications, including incorrect threshold overrides. Repeat the complete pass after a change. Do not select successful retries or add case-specific routing rules.

### Mailpit verification

1. Use a distinct synthetic sender such as `tester+001@example.com`. From the response UUID, form the [Mailpit filter](https://mailpit.axllent.org/docs/usage/search-filters/) `message-id:UUID@router.example.com` with the actual UUID and no angle brackets. URL-encode the filter as the `query` value of `GET /api/v1/search` on port 8025.
2. Poll every 200 ms for up to five seconds. Require a single match and check again at the end of the observation window. Use the internal Mailpit ID in `GET /api/v1/message/{id}/raw` per the [Mailpit API](https://mailpit.axllent.org/docs/api-v1/). Preserve unrelated messages.
3. Decode MIME and verify the [email invariants](api.md#email-invariants). Verify the SMTP envelope separately at the adapter boundary. For failures before delivery, require zero submissions and zero matching messages. For `delivery_unknown`, check the attempt count and record the observed mailbox state.

## Deterministic contract tests

Use controlled HTTP and SMTP responses. No model download is needed.

| ID | Stimulus | Required outcome |
|---|---|---|
| T01 | Compare catalogue, tool enum and Basal criteria. Verify each Qwen demonstration has one permitted call and no demonstration duplicates an evaluation message. Validate OpenAPI examples separately. | Matching internal codes and five distinct fixed recipients. The public schema omits the catalogue. |
| T02 | Missing media type, malformed JSON, extra `to`, missing fields, array, number, null, whitespace, NUL or 2,001 characters | 415 or 422 per contract. No inference or delivery. |
| T03 | Display name, address list, CR/LF, over 254 characters, then a valid mixed-case address with a plus tag | Reject invalid addresses before normalization. Preserve the valid original in `Reply-To`. |
| T04 | One character, 2,000 characters, emoji, blank lines, or literal `Bcc: x@example.org` in the body | Preserve text under MIME normalization. No extra header or recipient. |
| T05 | One valid Qwen call with optional accompanying text and fixed input demonstrations | Execute only the new call. One inference, one tool execution, one recipient. |
| T06 | JSON-like content, no calls, two calls, wrong name, extra `to`, missing or invalid class, stringified arguments | For each, test valid and invalid correction. No SMTP before validation. Exactly one delivery or `502 submission_failed` with none. |
| T07 | Malformed upstream JSON, HTTP error, timeout, lost connection or truncation | Correct 502, 503 or 504. No automatic fallback. Verify the correction consumes only the time left in the original decision budget. |
| T08 | All Basal classes, missing choice, list, unknown code, missing confidence, null, string, boolean, non-finite or out-of-range value | One `choice` question, no tools. Reject invalid decoded fields with `502 submission_failed` even for `other` or threshold zero. Never derive a missing score. |
| T09 | SMTP unavailable, explicit rejection, dropped connection during DATA, failed QUIT after acceptance | Internal outcomes are `not_ready`, `smtp_rejected`, `delivery_unknown` and success. Verify the corresponding [sender codes](api.md#failure-semantics). At most one SMTP attempt and no further inference. |
| T10 | Concurrent submissions, new request after exception, repeated sequential POSTs | Second concurrent request receives `503 service_unavailable`. Release the slot after failure. Sequential requests have independent IDs and contexts. |
| T11 | Unique synthetic input markers and attempted instruction injection | The separate sender field stays out of inference. Logs and HTTP responses exclude input and model traces. No unapproved SMTP parameters reach the transport. |
| T12 | Evaluation fixtures containing errors, wrong classes, recovered calls and all threshold effects | Verify denominators, final confusion matrix, p95, attempt counts and distinct sources of `other`. No real messages. |
| T13 | All [threshold examples](routing.md#basal-confidence-threshold) plus `p_max=0.75` and `confidence=0.6875` at 0.70 | The extra case routes to `other`. Check the internal reason and department against the subject, envelope and `To`. One decision and one message. |
| T14 | Basal threshold unset, valid, empty, `0,7`, `NaN`, `inf`, `-0.01` and `1.01`. Repeat invalid input in Qwen mode. | Default is 0.50. Valid input replaces it. Invalid input blocks Basal startup only. |
| T15 | Submit valid messages for every department and a threshold override. Exercise each error mapping and inspect the generated schema. | Success contains only `request_id` and `status=accepted`. Errors contain only `request_id` and the [mapped code](api.md#failure-semantics). No internal routing data in HTTP headers, bodies, Swagger or email diagnostics. |
| T16 | Supply `debug` or `strategy` as additional body fields, then as query parameters or headers. Correlate a normal submission with the operator event. | Extra body fields return 422. Query parameters and headers cannot change the strategy or expose diagnostics. The operator can match the event and captured message by UUID without logging sender or message text. |

## Deployment and comparison

| ID | Procedure | Required outcome |
|---|---|---|
| I01 | Restart with cached models | No weight download. An immediate request succeeds. Probes send no mail. |
| I02 | Simulate unavailable source or invalid Basal checksum in an isolated stack | Startup fails visibly, readiness stays false and logs identify the stage. Recovery succeeds after correction. |
| I03 | Interrupt Ollama and Mailpit separately, then restore each | Liveness stays 200. Readiness transitions to 503 and recovers. No substitution of another strategy or fallback address. |
| B01 | Start with Basal on fresh storage, then switch to Qwen and back | One Ollama service and persistent cache. Check unchanged daemon identity, required capabilities and five-class System One responses. Verify the observed confidence formula within 0.00001 on the reference version. |
| B02 | Repeat W02, W06 and W07 with Basal | Same public contract and email invariants. Report classification and threshold errors independently of the Qwen baseline. |
| M01 | Run `make up` from a clean checkout, then `make basal`, `make qwen` and `make up` with `ROUTING_MODE=basal` configured in the environment. | Each invocation returns after readiness with the expected mode. The switch targets override the mode only for the invocation. Confirm unchanged Ollama identity, persistent cache and unchanged `.env`. |
| M02 | Run `make test` with no services running, then check `make logs` against a running API and finish with `make down`. | Tests require no weights or live dependencies and propagate failures. Logs correlate with a submission UUID. Interrupting logs leaves the stack running. Shutdown preserves weights and reports. |
| E01 | Execute [`make evaluate`](evaluation.md#execution) from a stopped stack. | Only Ollama and the evaluator start. A fresh run directory contains `qwen.json` and `basal.json` with 50 matching case IDs each and the same dataset hash. `comparison.md` separates the 40 test cases from development results and includes paired outcomes, errors and threshold impact. The console reports the summary and path. |
| E02 | Run `make evaluate` with each API mode active in turn. Record container IDs, start times, mode, configuration and mailbox state before and after each run. | Both strategies run in each comparison. The API, Mailpit and Ollama keep their identities and start times. The live mode and threshold remain unchanged. No new mail, submission requests or SMTP connections originate from evaluation. |
| E03 | Repeat evaluation with an invalid threshold, unavailable weights on a cache miss, a failed warm-up and an interrupted report write. Separately inject one per-case timeout. | Run-level failures return nonzero without changing the live configuration, sending mail, replacing past results or publishing a complete comparison. An isolated timeout remains in the denominator of a complete run. |

Baseline acceptance requires W01–W07, including startup without Make. The extended release also requires T01–T16, I01–I03, B01–B02, M01–M02 and E01–E03. Any delivery outside the catalogue fails acceptance regardless of accuracy.
