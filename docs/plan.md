# Implementation plan

## Delivery stages

The project separates model compatibility, application correctness and routing quality. Each stage has an observable exit condition. The [acceptance matrix](acceptance.md) defines the test IDs.

| Stage | Deliverable | Exit condition |
|---|---|---|
| 1. Inference compatibility | Reproducible CPU probes for `/api/chat` and `/v1/systemone` in the same container | Confirmed for the reference image on ARM64. Both models return valid responses for the two source examples across a model switch. |
| 2. Public contract | Python package, locked dependencies, FastAPI routes, catalogue, UUIDs, validation and error mapping | T01–T03 and the response checks in T15 pass. The generated schema agrees with [OpenAPI](openapi.yaml). Strategy doubles are confined to tests. |
| 3. Mail delivery | Request context, MIME builder and SMTP adapter | T04, T09 and T10 pass. A real Mailpit message is retrievable by its request UUID. |
| 4. Qwen agent | Tool definition, complete call validation, bounded correction and one-attempt guard | T05–T07 and T11 pass. An actual model call delivers a message. The text-only negative control sends none. |
| 5. Baseline deployment | Single Compose file, Qwen provisioning, health checks, root README and Makefile targets `up`, `qwen`, `logs`, `test` and `down` | W01–W07, I01–I03, M02 and T15–T16 pass in default mode. Verify startup without Make. Resolve known demonstration errors before sign-off. |
| 6. Basal classification | Verified GGUF import into the existing daemon, `choice` adapter, operator threshold, final recipient mapping and `make basal` | T08, T13–T16, B01–B02, I01–I03 and M01 pass. Switching back restores the baseline without a new daemon. |
| 7. Comparative evaluation | Recording transport, one-shot evaluator, `make evaluate` and persistent comparison reports | T12 and E01–E03 pass. Verify isolation, threshold impact, failure handling and comparable timing data. |
| 8. Release verification | Clean checkout and evidence review | All required source, build and test files are tracked. The documented workflow works without local development dependencies. |

## Component boundaries

One Python package is sufficient for the API. Only the API, Ollama and Mailpit run continuously. The application uses plain functions and one request-scoped delivery object. No plugin registry or agent framework is required.

| Module | Responsibility |
|---|---|
| `app/main.py` | Configure FastAPI, startup checks, admission control and the selected strategy. |
| `app/schemas.py` | Define request validation, response models and public error schemas. |
| `app/config.py` | Read deployment settings and validate the active configuration. |
| `app/catalogue.py` | Define the five department descriptions and destinations. |
| `app/prompts.py` | Build native Qwen chat requests and Basal System One questions. |
| `app/routing.py` | Validate tool calls or choices, apply policy and execute the single delivery. |
| `app/mail.py` | Build the email, guard against repeated attempts and manage SMTP state. |
| `app/model_init.py` | Provision the selected model and verify its capability. |
| `app/evaluate.py` | Prepare and run both strategies in sequence with a recording transport. Generate per-strategy JSON and the Markdown comparison. |
| `app/metrics.py` | Calculate metrics and replay recorded confidence scores. |
| `Makefile` | Expose the [operator targets](deployment.md#makefile-targets) as thin wrappers around Compose. Keep routing, model provisioning and metric calculations in Python. |

Inject the HTTP client, clock and mail transport at their boundaries. Keep deterministic tests separate from Mailpit integration and real-model checks. Provide a containerized test command and record dependencies in `pyproject.toml` and `uv.lock`. Build dependencies into the image before startup.

## Verification and change management

- Add a failing behavioral check for each new contract or regression before implementing the change. Record the scenario ID, revision, commands and outcome. Verify changed adapters against their real service.
- Resolve schema references before comparing generated and published OpenAPI. Check paths, methods, required fields, unknown-field rejection, limits, enums, statuses and error codes. Ignore component naming and ordering differences that do not alter behavior.
- For missing Qwen calls, check the template, model digest, tool declaration, demonstrations and `think` setting. Change one variable at a time on development cases. Never recover a delivery directive by parsing free text.
- For a rejected System One request, verify the image, `decision` capability, exact source checksum, model alias and request schema. Reproduce the failure directly against Ollama. A change to the serving architecture requires an explicit specification revision.
- Measure model load separately from steady-state latency. Preserve timeouts in reports. Repeat baseline tests after any change to the shared daemon.

## Release checklist

The root README explains the architecture, why the optional Basal experiment omits tool calling and what the comparison showed. Include prerequisites, the default `docker compose up -d` command, Swagger and Mailpit URLs, a copyable request, the expected receipt, `To` and `Reply-To` values, and shutdown instructions.

Keep configuration, diagnostics and the command reference in [Deployment](deployment.md). Document the comparison procedure and its limitations in [Evaluation](evaluation.md). Keep full reports local. Exclude model binaries, credentials, personal data and transient test files from the repository. Verify every release instruction from a clean checkout.
