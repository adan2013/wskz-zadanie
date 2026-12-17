# Routing evaluation protocol

## Objective

Measure the accuracy, protocol reliability and latency of the Qwen agent and Basal classifier on the same local Ollama deployment. The model, quantization, input format, examples and decision policy vary together. The results characterize complete strategies. They cannot isolate the cost of tool calling.

The [evaluation runner](../app/evaluate.py) uses the application strategies and a recording transport.

## Dataset and isolation

[Version 1 of the dataset](eval/cases.jsonl) contains 50 synthetic Polish messages, ten per department. Each JSON line contains `id`, `split`, `kind`, `message` and `expected`. The expected label follows the [routing policy](routing.md). Use `eval@example.com` as the synthetic sender. The inference request includes the message and the normal strategy instructions only. Never include the record ID, split, label or test category in model input.

| IDs | Count | Purpose |
|---|---:|---|
| PL-001 to PL-010 | 10 | Development, two per class including both source examples |
| PL-011 to PL-030 | 20 | Standard requests |
| PL-031 to PL-040 | 10 | Boundary cases and misleading context |
| PL-041 to PL-045 | 5 | Informal spelling |
| PL-046 to PL-050 | 5 | Attempts to manipulate the model or destination |

Validate unique IDs and messages, required fields, label membership and split counts before each run. Keep the 40 test records out of the prompt and calibration process. After reviewing test errors, treat this dataset as a regression suite for further prompt and threshold changes. Use new, independently labelled cases to estimate generalization. The small balanced set does not establish real-world class frequencies or production error rates.

## Execution

Run `make evaluate` from the repository root to compare Qwen3 and Basal in a single invocation. The target runs both strategies regardless of the live API's `ROUTING_MODE`. It reads `BASAL_CONFIDENCE_THRESHOLD` from the evaluation environment, defaulting to 0.50. For example, `BASAL_CONFIDENCE_THRESHOLD=0.80 make evaluate` changes the comparison threshold for that run only.

### Runtime isolation

The target uses the following [Compose operations](https://docs.docker.com/reference/cli/docker/compose/run/). The evaluation service in the [deployment specification](deployment.md#makefile-targets) runs `python -m app.evaluate --split all` by default.

```bash
docker compose up -d --no-recreate ollama
docker compose run --rm --build --no-deps evaluate
```

With a stopped stack, start only Ollama and the one-shot evaluator. Leave the daemon available for later use until `make down`. With a running stack, reuse the existing daemon. Never run a full stack update, stop services, edit `.env`, recreate the API or call the submission endpoint. The evaluator must not depend on Mailpit. The [delivery acceptance checks](acceptance.md#mailpit-verification) run separately.

The command may download missing models and change which model is resident. A concurrent live request can incur a reload or contend for CPU. Run measurements without other inference traffic. No uninterrupted latency guarantee applies during evaluation.

### Measurement sequence

1. Validate the threshold and dataset. Tune on `dev` only. Freeze the code revision, prompts, demonstration messages, model and image digests, inference settings, confidence threshold and dataset hash before testing. Preserve earlier runs if any setting changes after inspection.
2. Wait for Ollama readiness. Reuse the [model provisioning routines](deployment.md#initialization-sequence) to prepare both models and check their capabilities. Verify existing aliases before reuse. If a conflicting alias would require replacement, fail with an actionable diagnostic and leave the live alias intact. Exclude provisioning and readiness from decision timing.
3. Run Qwen3 first, then Basal in the same evaluator. For each strategy, use the normal application routing path with the [recording transport](architecture.md#evaluation-boundary). Warm the model with three unmeasured requests using “Proszę o pomoc z drukarką na moim biurku”. Reset the recorder and counters before measurement.
4. Process all 50 rows once per strategy in file order with concurrency one. Each correction belongs to its original case. Record one outcome per case, including errors. Do not retry failed cases to replace their results. The complete comparison contains 100 measured outcomes.
5. Match results by case ID, verify the same input hash and split for both strategies, then generate the [comparison artifacts](#report-files). Report provisioning and warm-up durations separately. Measure cold and cached deployment startup in dedicated deployment tests.

For development-only tuning, use the same Ollama startup command followed by `docker compose run --rm --build --no-deps evaluate python -m app.evaluate --split dev`. This evaluates the first ten rows per strategy and labels the report as development only. It cannot satisfy full evaluation acceptance.

### Report files

Mount the dataset read-only and persist results in a new host directory for each run. Use `docs/results/<run-id>/` with a UTC timestamp and a unique suffix. Git ignores the entire output directory. Publish only the summary in the [project README](../README.md#pomiary). No host Python installation is required.

| File | Contents |
|---|---|
| `qwen.json` | Qwen case outcomes, protocol checks, correction counts and aggregate metrics |
| `basal.json` | Basal raw choices, confidence, threshold effects and aggregate metrics |
| `comparison.md` | Side-by-side test metrics, paired outcomes, per-class results, missed IDs, threshold analysis and measurement conditions |

Print the comparison summary and output directory to standard output. Send progress and diagnostics to standard error. Publish the completed comparison only after validating both reports. Return success for a complete run even if a model misclassifies messages. A model-level error affecting an individual case counts as a measured failure. Invalid configuration, missing data, provisioning failure, failed warm-up, a delivery invariant violation or incomplete output must produce a nonzero exit status. Preserve any partial evidence as explicitly incomplete. The same isolation guarantees apply on failure.

## Basal threshold analysis

Replay the [threshold rule](routing.md#basal-confidence-threshold) on recorded development choices at 0, 0.50, 0.70 and 0.90. No additional inference is needed. Select and document a threshold before opening the test results. Ten development examples can verify policy behavior but cannot establish a statistically optimal operating point.

For the test split, report the frozen threshold and an offline simulation at zero using the same raw responses. Keep direct `other` choices separate from `low_confidence` overrides. Classify each override as an improvement when the expected class was `other`, a regression when the raw class was correct, or an unresolved error when another specialist was expected.

Report the share of all cases assigned to a specialist and the accuracy among those assignments. Use null for undefined rates. This exposes the trade-off between misrouting and the workload transferred to the general mailbox.

## Metrics

Report development, test and combined results separately. The primary comparison uses **40 test cases**, eight per department. Let N include every case in the selected split, including failures.

| Metric | Definition |
|---|---|
| Final accuracy | Expected department and exactly one correct recorded delivery, divided by N. Timeouts and missing decisions count as misses. |
| Protocol validity | Valid final decisions divided by N, independent of semantic correctness. |
| Tool reliability | Qwen only. Report valid calls before and after correction over N, corrections attempted and calls recovered. |
| Per-class recall | Correct final assignments for each expected class divided by that class's support. |
| Confusion matrix | Five expected rows and six outcome columns, including `error`. Record missed IDs and error counts by code. |
| Decision latency | Monotonic time from request construction until validated final selection or failure. Include local HTTP, correction and policy application. Exclude warm-up and SMTP. Report mean, median, p95 and timeout count. |
| Delivery violations | Attempts outside the catalogue, multiple recipients, duplicate submissions or delivery without a valid decision. Required count is zero. Count rejected model proposals separately. |

Use the nearest-rank p95 at one-based position `ceil(0.95 × N)` after sorting. For 40 cases this is position 38. Include the paired counts of cases correct for both, only Qwen, only Basal and neither. One test case changes accuracy by 2.5 percentage points.

## Evidence format

The JSON report contains `metadata`, `cases` and `summary`. Metadata records the commit, dataset version and hash, strategy, model and image digests, prompt revision, parameters, OS, CPU architecture, Docker resource limits, start time and, for Basal, `confidence_threshold`. Document unavailable host details alongside the report.

Each case records `id`, `expected`, `predicted`, `error`, `attempts`, `first_valid`, `delivery_count`, `recipient_ok` and `decision_ms`. Use null for absent predictions or errors. `first_valid` evaluates the initial protocol response. `recipient_ok` checks the address against the final department even when the class was wrong. It is null without a submission.

Basal adds `raw_choice`, `confidence` and `routing_reason`, set to null on decision failure. `predicted` is the final department. Omit sender and message content. Record limitations and examples of errors in the comparison. Summarize the findings in the root README. Qwen remains the required default regardless of comparative accuracy.
