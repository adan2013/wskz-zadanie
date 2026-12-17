"""Run both local models on synthetic cases with a recording mail transport."""

import argparse
import hashlib
import json
import os
import platform
import signal
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

from app.catalogue import RECIPIENTS
from app.config import MODELS, OLLAMA, basal_threshold
from app.mail import Delivery
from app.metrics import replay, summarize
from app.model_init import prepare
from app.prompts import OPTIONS, chat_request, choice_request
from app.routing import route

DATA = Path("docs/eval/cases.jsonl")
WARMUP = "Proszę o pomoc z drukarką na moim biurku"


def dataset():
    rows = [json.loads(line) for line in DATA.read_text().splitlines()]
    if (
        len(rows) != 50
        or len({r["message"] for r in rows}) != 50
        or any(set(r) != {"id", "message", "expected", "split", "kind"} for r in rows)
        or [r["id"] for r in rows] != [f"PL-{i:03d}" for i in range(1, 51)]
    ):
        raise ValueError("Invalid dataset version 1")
    counts = Counter((row["split"], row["expected"]) for row in rows)
    for code in RECIPIENTS:
        if counts["dev", code] != 2 or counts["test", code] != 8:
            raise ValueError("Invalid split or department balance")
    return rows


def measure(client, mode, threshold, case):
    sent = []
    delivery = Delivery(str(uuid4()), "eval@example.com", case["message"], sent.append)
    result = route(client, delivery, mode, threshold)
    code = result.department
    if code is None:
        if sent or delivery.attempted or not result.error:
            raise RuntimeError("Invalid delivery after decision failure")
    elif (
        len(sent) != 1
        or sent[0].get_all("To") != [RECIPIENTS[code]]
        or sent[0]["Cc"]
        or sent[0]["Bcc"]
        or result.error
    ):
        raise RuntimeError("Delivery invariant failed")
    row = {key: case[key] for key in ("id", "expected", "split", "kind") if key in case}
    row.update(
        predicted=code,
        error=result.error,
        attempts=result.attempts,
        first_valid=result.first_valid,
        delivery_count=len(sent),
        recipient_ok=True if sent else None,
        decision_ms=result.decision_ms,
    )
    if mode == "basal":
        row.update(
            raw_choice=result.raw_choice,
            confidence=result.confidence,
            routing_reason=result.routing_reason,
        )
    return row


def metadata(mode, threshold):
    prompt = chat_request("") if mode == "qwen" else choice_request("")
    source = b"".join(path.read_bytes() for path in sorted(Path("app").glob("*.py")))
    return {
        "started": datetime.now(UTC).isoformat(),
        "revision": os.getenv("REVISION", "unknown"),
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "strategy": mode,
        "model": MODELS[mode],
        "dataset_version": 1,
        "dataset_sha256": hashlib.sha256(DATA.read_bytes()).hexdigest(),
        "prompt_sha256": hashlib.sha256(json.dumps(prompt).encode()).hexdigest(),
        "parameters": OPTIONS if mode == "qwen" else {"confidence_threshold": threshold},
        "platform": platform.platform(),
        "cpus": os.cpu_count(),
        "memory_bytes": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
        "ollama_image": os.getenv("OLLAMA_IMAGE"),
        "python_base_image": os.getenv("PYTHON_IMAGE"),
    }


def evaluate(client, mode, threshold, cases):
    info = metadata(mode, threshold)
    start = time.monotonic()
    signal.alarm(1800)
    info["model_digest"] = prepare(client, mode, evaluation=True)
    signal.alarm(0)
    info["provision_seconds"] = round(time.monotonic() - start, 2)
    start = time.monotonic()
    for _ in range(3):
        sample = measure(client, mode, threshold, {"message": WARMUP})
        if sample["error"]:
            raise RuntimeError(f"Warm-up failed for {mode}: {sample['error']}")
    info["warmup_seconds"] = round(time.monotonic() - start, 2)
    rows = []
    for case in cases:
        row = measure(client, mode, threshold, case)
        print(mode, case["id"], row["predicted"] or row["error"], file=sys.stderr)
        rows.append(row)
    summary = {}
    for split in ("dev", "test", "all"):
        subset = [r for r in rows if split == "all" or r["split"] == split]
        if subset:
            stats = summarize(subset)
            if mode == "basal":
                levels = {0, threshold, 0.5, 0.7, 0.9} if split == "dev" else {0, threshold}
                stats["thresholds"] = [replay(subset, t) for t in sorted(levels)]
            summary[split] = stats
    return {"metadata": info, "cases": rows, "summary": summary}


def comparison(qwen, basal, split):
    q, b = qwen["summary"][split], basal["summary"][split]
    pairs = Counter()
    for left, right in zip(qwen["cases"], basal["cases"], strict=True):
        if left["id"] != right["id"] or left["split"] != right["split"]:
            raise ValueError("Unpaired cases")
        if left["split"] == split:
            pairs[
                left["predicted"] == left["expected"], right["predicted"] == right["expected"]
            ] += 1
    lines = [
        f"# Routing comparison · {split} ({q['n']} cases)",
        "",
        "| Metric | Qwen3 | Basal |",
        "|---|---:|---:|",
    ]
    for key in (
        "correct",
        "accuracy",
        "valid",
        "mean_ms",
        "median_ms",
        "p95_ms",
        "timeouts",
        "delivery_violations",
    ):
        lines.append(f"| {key.replace('_', ' ').capitalize()} | {q[key]} | {b[key]} |")
    for code in RECIPIENTS:
        lines.append(f"| {code} recall | {q['recall'][code]:.1%} | {b['recall'][code]:.1%} |")
    lines.extend(
        [
            "",
            f"Both correct {pairs[True, True]}, Qwen only {pairs[True, False]}, "
            f"Basal only {pairs[False, True]}, neither {pairs[False, False]}.",
            "",
            f"Qwen returned {q['first_valid']} valid initial calls. "
            f"Corrections recovered {q['recovered']} of {q['corrections']} attempts.",
            "",
        ]
    )
    for name, stats in [("Qwen", q), ("Basal", b)]:
        errors = ", ".join(f"{n} × {code}" for code, n in stats["errors"].items())
        lines.append(
            f"- {name} missed {', '.join(stats['missed']) or 'no cases'}. "
            f"Protocol or transport failures — {errors or 'none'}."
        )
    if q["missed"] or b["missed"]:
        lines.extend(
            ["", "| Case | Expected | Qwen3 | Basal raw | Basal final |", "|---|---|---|---|---|"]
        )
        for left, right in zip(qwen["cases"], basal["cases"], strict=True):
            if left["id"] in q["missed"] or left["id"] in b["missed"]:
                lines.append(
                    f"| {left['id']} | {left['expected']} | {left['predicted'] or left['error']} | "
                    f"{right['raw_choice'] or '–'} | {right['predicted'] or right['error']} |"
                )
    lines.extend(
        [
            "",
            "## Basal threshold replay",
            "",
            "| Threshold | Accuracy | Specialist share | Specialist accuracy | Improvements | Regressions | Unresolved | Direct other |",
            "|---|---|---|---|---|---|---|---|",
        ]
    )
    for policy in b["thresholds"]:
        values = [
            ", ".join(policy[k]) or "–"
            for k in ("improvements", "regressions", "unresolved", "direct_other")
        ]
        acc = policy["specialist_accuracy"]
        values.insert(0, f"{acc:.1%}" if acc is not None else "–")
        lines.append(
            f"| {policy['threshold']} | {policy['accuracy']:.1%} | {policy['specialist_share']:.1%} | "
            + " | ".join(values)
            + " |"
        )
    info = basal["metadata"]
    lines.extend(
        [
            "",
            f"Configured threshold {info['parameters']['confidence_threshold']}. "
            f"One request at a time on {info['platform']} with {info['cpus']} visible CPUs. "
            "Three warm-ups per model. Timings exclude SMTP. The small synthetic sample compares whole strategies. "
            "See [Qwen](qwen.json) and [Basal](basal.json) for all splits, run conditions and individual outcomes.",
            "",
        ]
    )
    return "\n".join(lines)


def main(split):
    threshold = basal_threshold()
    cases = [row for row in dataset() if split == "all" or row["split"] == split]
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6]
    output = Path("docs/results") / run_id
    partial = output.with_name(run_id + "-incomplete")
    partial.mkdir()
    with httpx.Client(base_url=OLLAMA, timeout=1800) as client:
        for attempt in range(90):
            try:
                client.get("/api/version", timeout=2).raise_for_status()
                break
            except httpx.HTTPError:
                if attempt == 89:
                    raise
                time.sleep(2)
        reports = {}
        for mode in ("qwen", "basal"):
            report = evaluate(client, mode, threshold, cases)
            (partial / f"{mode}.json").write_text(json.dumps(report, indent=2) + "\n")
            reports[mode] = report
    if (
        reports["qwen"]["metadata"]["dataset_sha256"]
        != reports["basal"]["metadata"]["dataset_sha256"]
    ):
        raise ValueError("Dataset changed during evaluation")
    summary = comparison(**reports, split="test" if split == "all" else "dev")
    (partial / "comparison.md").write_text(summary)
    partial.rename(output)
    print(summary, output, sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "all"), default="all")
    main(parser.parse_args().split)
