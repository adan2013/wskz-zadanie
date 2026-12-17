# Deployment and readiness

## Operating model

One `docker-compose.yml` defines the API, Mailpit and a shared local Ollama service. Only one routing strategy handles requests at a time. Selecting a different strategy changes the API and initialization configuration while retaining the Ollama service and its model cache. The following commands start and switch the local stack. After editing application code, use `docker compose up -d --build` to refresh the images.

```bash
# Default stack
docker compose up -d
curl -fsS http://127.0.0.1:8000/health/ready

# Switch to classification using the same model service
ROUTING_MODE=basal BASAL_CONFIDENCE_THRESHOLD=0.50 docker compose up -d

# Restore the default strategy
ROUTING_MODE=qwen docker compose up -d
docker compose ps -a
docker compose down
```

Docker with Compose v2, free host ports and initial access to public images and model repositories are assumed. No host Python installation, GPU, manual model import or environment file is required. Publish only `127.0.0.1:8000` for the API and `127.0.0.1:8025` for the Mailpit UI. The test used a temporary loopback port for direct probes. The application deployment keeps inference and SMTP internal.

| Service | Image | Responsibility |
|---|---|---|
| `api` | Built from official `python:3.12-slim` | One Uvicorn worker. Serves HTTP and invokes the selected strategy. |
| `mailpit` | `axllent/mailpit` | Captures SMTP on port 1025. Serves HTTP on 8025. No relay or persistent mailbox volume. |
| `ollama` | `ollama/ollama@sha256:d7edb5650ebf7affccf385e66c64dd65c73bb4d49b8d56f9d1250f5873ffcc06` | Ollama 0.40.22 on `http://ollama:11434`. Named volume at `/root/.ollama` shared across strategy changes. |
| `model-init` | API image, one-shot command | Ensures the selected model exists and has the required capabilities. |
| `ready` | API image, one-shot command | Depends on a healthy API so the startup command waits for readiness. |
| `evaluate` | API image, one-shot command under the `tools` profile | Runs both strategies with a recorder on the inference network only. No published ports or SMTP dependency. |
| `test` | Test image with development dependencies, `tools` profile | Runs the deterministic test suite with no running stack or model weights required. |

Isolate the SMTP and model networks. The API joins both. Initialization needs access to the relevant download source. Do not mount the Docker socket. The Python base, Mailpit and Ollama images are pinned by digest. Integration testing covers Linux ARM64 on CPU.

## Makefile targets

The repository root `Makefile` exposes the following phony targets. Each propagates command failures to the caller. Make is an optional convenience for operators. A fresh checkout must still support the full baseline through `docker compose up -d` alone. The `tools` profile stays inactive during normal startup.

| Target | Required behavior |
|---|---|
| `make up` | Run `docker compose up -d` with the configured environment. A clean checkout selects Qwen3. |
| `make basal` | Run `ROUTING_MODE=basal docker compose up -d` and wait for Basal readiness. Honor the configured threshold. |
| `make qwen` | Run `ROUTING_MODE=qwen docker compose up -d` and wait for Qwen readiness. |
| `make logs` | Follow structured API events with `docker compose logs -f api`. Interrupting the log stream leaves services running. |
| `make evaluate` | Execute the [two-strategy evaluation](evaluation.md#execution) and print the comparison and report directory. |
| `make test` | Run `docker compose run --rm --build --no-deps test` for the deterministic tests. Do not fetch weights or contact live model or mail services. |
| `make down` | Run `docker compose down`. Preserve model volumes and host-side reports. |

The switch targets override `ROUTING_MODE` for that invocation only. They never edit `.env`. The selected API container retains its setting until reconfigured. A subsequent `make up` reads the current shell and `.env` again. For a persistent choice, set `ROUTING_MODE` in the environment. For a one-time threshold override, use `BASAL_CONFIDENCE_THRESHOLD=0.80 make basal`.

## Configuration

| Variable | Consumer | Default | Meaning |
|---|---|---|---|
| `ROUTING_MODE` | `api` and `model-init` | `qwen` | Exactly `qwen` or `basal`. Unknown values fail startup. |
| `BASAL_CONFIDENCE_THRESHOLD` | `api` and `evaluate` | `0.50` | Finite decimal from 0 to 1 inclusive. Checked at Basal API startup and before every comparison. |
| `OLLAMA_CONTEXT_LENGTH` | `ollama` | `8192` | Context used in the test. Qwen also sets `num_ctx` explicitly. |
| `OLLAMA_MAX_LOADED_MODELS` | `ollama` | `1` | Both models can remain on disk. A change of model can incur a reload. |
| `OLLAMA_NUM_PARALLEL` | `ollama` | `1` | Serial inference for the CPU budget. |
| `OLLAMA_NO_CLOUD` | `ollama` | `1` | Local inference only. |

Use `${ROUTING_MODE-qwen}` for `api` and `model-init` and `${BASAL_CONFIDENCE_THRESHOLD-0.50}` for `api` and `evaluate` in Compose. The single hyphen preserves explicit empty values for validation. Reject empty strings, decimal commas, non-numeric text, NaN, infinity and out-of-range values for the active threshold. A value of zero disables overrides. A value of one requires full confidence for specialist routing. See the [decision table](routing.md#basal-confidence-threshold).

Operators may set variables in the shell or an optional `.env`. Reapply `up -d` after changes. Changing the threshold does not require new weights. A model change must rerun the selected initialization and readiness checks. Keep deployment settings for `ollama` independent of `ROUTING_MODE` so the daemon can stay running.

## Model identity

| Property | Qwen3 | Basal |
|---|---|---|
| Ollama name | `qwen3:1.7b` | `basal-2.0-mini:q8_0` |
| Source | [Ollama registry](https://ollama.com/library/qwen3:1.7b) | [Basal 2.0 mini GGUF](https://huggingface.co/Remek/basal-2.0-mini-GGUF) |
| Quantization | Q4_K_M | Q8_0 |
| Required capability | `tools` | `decision` |
| Observed Ollama manifest SHA-256 | `8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7` | `6df1eb800ca9a9e7fa9ec34af8eb0a55048d2f07a02cca1f2a8cc517ca988f7b` |

Record actual manifest digests in test reports. A changed registry tag requires a warning and a repeat of the compatibility test. The Basal source file has its own mandatory checksum, distinct from the generated Ollama manifest.

## Initialization sequence

1. Start Mailpit and Ollama. Verify [Mailpit readiness](https://mailpit.axllent.org/docs/integration/healthcheck/) at `/readyz` and Ollama availability via `ollama list`. The initializer depends on a healthy Ollama.
2. Check `GET /api/tags` and `POST /api/show` for the selected name and capability. Reuse a matching cached model. Prepare only the selected model on a cache miss. An unused model may remain cached. The default boot must work with no Basal files and no Hugging Face access.
3. For Qwen, call [POST /api/pull](https://docs.ollama.com/api/pull) with `{"model":"qwen3:1.7b","stream":false}`. Require HTTP success and `status=success`.
4. For Basal, follow the import procedure below. Both paths finish by verifying the model and capability again. Initialization exits nonzero on failure.
5. The API depends on `service_completed_successfully` for `model-init` and healthy Mailpit and Ollama services. Run a synthetic inference with delivery disabled. Require a valid tool call within the permitted correction budget for Qwen, or a valid choice and confidence for Basal. A low-confidence result is a valid startup decision. Never send diagnostic mail.

### Basal import

Use [the decision GGUF file](https://huggingface.co/Remek/basal-2.0-mini-GGUF/resolve/b6b79ac00da308d93b39c6ca500792ce2ee83a6f/basal-2.0-mini-Q8_0-decision.gguf) from revision `b6b79ac00da308d93b39c6ca500792ce2ee83a6f`. Its expected size is 1,699,570,624 bytes. Its SHA-256 is `1d7750a7fc77fb08082236623fce4f999f28f0e8c726a05b84bf82ba7993103c`. The embedded System One template and decision metadata are required.

1. Check `HEAD /api/blobs/sha256:<file-digest>`. On a missing blob, stream the pinned file to temporary storage, verify size and checksum, then stream it to `POST /api/blobs/sha256:<file-digest>` as `application/octet-stream`. Require HTTP 201. Avoid buffering the full model in memory. Clean up temporary files after use.
2. Register the verified blob with [POST /api/create](https://docs.ollama.com/api/create). The tested request used automatic capability detection.

```json
{
  "model": "basal-2.0-mini:q8_0",
  "files": {
    "basal-2.0-mini-Q8_0-decision.gguf": "sha256:1d7750a7fc77fb08082236623fce4f999f28f0e8c726a05b84bf82ba7993103c"
  },
  "stream": false
}
```

3. Require HTTP 200 and `status=success`. If a cached Basal manifest differs from the verified reference, verify the underlying source or rebuild the alias from the pinned blob before use. Reject missing `decision` support. No auxiliary inference server is needed.

## Readiness and recovery

[Compose dependency conditions](https://docs.docker.com/compose/how-tos/startup-order/) apply to dependencies. A final `ready` service must depend on `api` with `service_healthy`, then exit successfully. Verify that `docker compose up -d` returns with the API usable on cold startup, warm startup and strategy changes.

- Readiness requires a successful startup probe, a responsive Ollama with the selected model registered and a valid SMTP greeting. Avoid periodic inference. A busy submission slot does not imply an outage. Dependency loss yields 503 until checks recover. Liveness remains independent.
- Allow 30 minutes total for model preparation and at most three download attempts for transient errors. Checksum failure or an unavailable revision blocks startup. Allow up to 180 seconds per service for model loading and startup probes. Verify that health check commands exist in each image.
- Inspect `docker compose ps -a` and service logs for the failing stage. Restore connectivity or disk space before retrying. Preserve existing caches. Use an isolated Compose project and new volumes for cold-start tests. Never clear unrelated Docker resources.

### Missing mail network after a rebuild

If both dependencies are healthy but readiness returns 503, compare the API's actual networks with the two listed under `api.networks` in `docker compose config`. An observed local rebuild left the API attached only to `inference`. The process could query Ollama but could not resolve the SMTP host.

```bash
docker inspect --format '{{json .NetworkSettings.Networks}}' "$(docker compose ps -q api)"
docker inspect --format '{{json .NetworkSettings.Networks}}' "$(docker compose ps -q mailpit)"
```

If only the declared mail network is missing, reconnect the API using the network name from the Mailpit inspection. Replace `PROJECT_mail` with that name. This preserves the in-memory mailbox.

```bash
docker network connect --alias api PROJECT_mail "$(docker compose ps -q api)"
curl -fsS http://127.0.0.1:8000/health/ready
```
