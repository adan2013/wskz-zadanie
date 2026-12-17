"""Pure calculations over recorded cases. Every row counts, including timeouts."""

from collections import Counter
from math import ceil
from statistics import mean, median

from app.catalogue import RECIPIENTS


def summarize(rows):
    n = len(rows)
    matrix = {code: dict.fromkeys([*RECIPIENTS, "error"], 0) for code in RECIPIENTS}
    misses = []
    for row in rows:
        matrix[row["expected"]][row["predicted"] or "error"] += 1
        if row["expected"] != row["predicted"]:
            misses.append(row["id"])
    times = sorted(r["decision_ms"] for r in rows)
    valid = sum(r["predicted"] is not None for r in rows)
    errors = Counter(r["error"] for r in rows if r["error"])
    return {
        "n": n,
        "correct": n - len(misses),
        "accuracy": (n - len(misses)) / n,
        "valid": valid,
        "valid_rate": valid / n,
        "first_valid": sum(r["first_valid"] for r in rows),
        "corrections": sum(r["attempts"] == 2 for r in rows),
        "recovered": sum(r["attempts"] == 2 and r["predicted"] is not None for r in rows),
        "matrix": matrix,
        "missed": misses,
        "errors": errors,
        "timeouts": errors["decision_timeout"],
        "recall": {
            code: counts[code] / sum(counts.values()) if sum(counts.values()) else None
            for code, counts in matrix.items()
        },
        "mean_ms": round(mean(times), 2),
        "median_ms": round(median(times), 2),
        "p95_ms": times[ceil(0.95 * n) - 1],
        "delivery_violations": sum(
            r["recipient_ok"] is False or r["delivery_count"] != int(r["predicted"] is not None)
            for r in rows
        ),
    }


def replay(rows, threshold):
    effects = {"improvements": [], "regressions": [], "unresolved": [], "direct_other": []}
    correct = specialists = correct_specialists = 0
    for row in rows:
        choice = row["raw_choice"]
        expected = row["expected"]
        if choice is None:
            continue
        if choice == "other":
            effects["direct_other"].append(row["id"])
        elif row["confidence"] < threshold:
            if expected == "other":
                effect = "improvements"
            elif choice == expected:
                effect = "regressions"
            else:
                effect = "unresolved"
            effects[effect].append(row["id"])
            choice = "other"
        else:
            specialists += 1
            correct_specialists += choice == expected
        correct += choice == expected
    return {
        "threshold": threshold,
        "accuracy": correct / len(rows),
        "specialist_share": specialists / len(rows),
        "specialist_accuracy": correct_specialists / specialists if specialists else None,
        **effects,
    }
