from app.metrics import replay, summarize


def test_metrics_include_errors_and_recovered_calls():
    rows = [
        dict(
            id=str(n),
            expected="it",
            predicted="it",
            attempts=1,
            recipient_ok=True,
            delivery_count=1,
            first_valid=True,
            decision_ms=n,
            error=None,
            raw_choice="it",
            confidence=0.8,
            routing_reason="model_choice",
        )
        for n in range(1, 21)
    ]
    rows[0].update(
        predicted=None,
        recipient_ok=None,
        delivery_count=0,
        error="decision_timeout",
        first_valid=False,
        raw_choice=None,
    )
    rows[1].update(predicted="other", confidence=0.3, routing_reason="low_confidence")
    rows[2].update(attempts=2, first_valid=False)
    stats = summarize(rows)
    assert stats["accuracy"] == 0.9 and stats["valid"] == 19
    assert stats["recovered"] == 1 and stats["p95_ms"] == 19
    assert stats["matrix"]["it"]["error"] == 1
    assert replay(rows, 0)["accuracy"] == 0.95
    assert replay(rows, 0.7)["regressions"] == ["2"]


def test_replay_distinguishes_direct_and_overridden_other():
    rows = [
        dict(id="1", raw_choice="other", confidence=0.1, expected="it"),
        dict(id="2", raw_choice="it", confidence=0.5, expected="other"),
        dict(id="3", raw_choice="it", confidence=0.5, expected="help_desk"),
    ]
    report = replay(rows, 0.7)
    assert report["specialist_accuracy"] is None
    assert report["direct_other"] == ["1"]
    assert report["improvements"] == ["2"]
    assert report["unresolved"] == ["3"]
