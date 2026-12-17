# WSKZ Message Router

**System specification 1.6 · 16 December 2026 · Proof of concept**

The service accepts a sender address and a free-form message, selects one of five departments and forwards the original text to a local test mailbox. The recipient can reply to the sender through `Reply-To`. The sender receives a request ID and confirmation of acceptance.

**Verification status.** CPU tests confirmed that a single Ollama instance can serve both models in sequence. The [project README](../README.md) includes setup instructions and a summary of the measurements.

## Scope and requirements

The [source brief](../TASK.md) defines the required deployment, API documentation, recipient list, agent behavior and email headers. The default configuration implements that contract. The alternative strategy evaluates whether a bounded classification task can be handled without a tool call. It shares the same API, local inference service and mail transport.

| Property | Default routing | Classification experiment |
|---|---|---|
| Start | `docker compose up -d` | `ROUTING_MODE=basal docker compose up -d` |
| Model | Qwen3 1.7B | Basal 2.0 mini Q8_0 |
| Ollama endpoint | `POST /api/chat` | `POST /v1/systemone` |
| Decision | One native `send_email(department)` tool call | One `choice` and a confidence score |
| Delivery | The agent executes the validated tool | The application applies the confidence threshold and submits the message |
| Acceptance | All baseline requirements, including tool calling | Separate evaluation. This path deliberately omits the required tool call. |

The operator selects one strategy at startup through `ROUTING_MODE`. The client cannot change it. A failure never switches the request to another model. The same Ollama instance can retain both models on disk while loading one at a time.

## Operator workflow

The required entry point remains `docker compose up -d`. The planned root [Makefile](deployment.md#makefile-targets) provides shortcuts for startup, strategy selection, logs, tests and shutdown. Make is optional.

Use `make evaluate` to [compare both strategies](evaluation.md#execution) in one run. A separate process exercises the routing code with a recording transport. It writes two JSON reports and a Markdown comparison without reconfiguring the API or sending email. The shared inference service can experience additional load during the run.

## Assumptions and limits

- The source brief leaves caller identity and access rights unspecified. The [submission contract](api.md#caller-boundary) treats senders as untrusted. Only operators inspect routing outcomes. This assumption does not authorize public deployment.
- Polish is the evaluation language. The system accepts Unicode text. Quality in other languages is unspecified.
- Department responsibilities, confidence policy, validation limits, timeouts and concurrency are project decisions. The source brief specifies the five addresses.
- The system runs locally with synthetic data. Swagger UI and Mailpit provide the demonstration interfaces. External email delivery, public access, authentication, durable queues, attachments and conversation history are outside scope.
- Each submission can initiate at most one SMTP transaction. A repeated POST is a new submission. The service provides no cross-request delivery guarantee.

## Specification index

| Document | Authority |
|---|---|
| [Routing policy](routing.md) | Department boundaries, Polish model inputs and confidence rules |
| [OpenAPI 3.1](openapi.yaml) and [HTTP and email contract](api.md) | Wire formats, validation, failure semantics and MIME invariants |
| [Architecture](architecture.md) | Component boundaries, inference protocols and side effects |
| [Deployment](deployment.md) | Startup order, model import, configuration and readiness |
| [Acceptance criteria](acceptance.md) | Requirement IDs, test conditions and evidence |
| [Evaluation protocol](evaluation.md) and [labelled cases](eval/cases.jsonl) | Dataset, measurement method and reporting |
| [Implementation plan](plan.md) | Dependencies, deliverables and exit criteria |

## Change control

A behavior change starts with its governing contract and associated acceptance cases. Update the automated checks before changing implementation. The OpenAPI document governs payload structure. The routing policy governs the meaning of labels. Version any change to the reference cases and record its impact on comparisons. Keep measured results tied to the configuration that produced them.
