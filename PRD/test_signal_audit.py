import json
import os
import tempfile

from signal_audit import GateResult, SignalDecisionTrace, record_trace


def test_trace_written_to_jsonl():
    """Decision traces should be written as JSONL."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, "trace.jsonl")
        os.environ["AUDIT_LOG_PATH"] = path

        trace = SignalDecisionTrace(
            symbol="XAUUSD",
            timeframe="M15",
            gates=[GateResult(name="risk_reward", passed=False, details={"rr": 1.2})],
            created_at="2025-01-01T00:00:00Z",
        )
        record_trace(trace)

        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.readlines()

        assert len(lines) == 1, f"Expected 1 trace line, got {len(lines)}"
        payload = json.loads(lines[0])
        assert payload["symbol"] == "XAUUSD"
        assert payload["timeframe"] == "M15"
        assert payload["gates"][0]["name"] == "risk_reward"
        assert payload["gates"][0]["passed"] is False

    print("PASSED: trace written to JSONL")
    return True


def run_all_tests():
    tests = [
        test_trace_written_to_jsonl,
    ]

    passed = 0
    failed = 0
    errors = []

    for test in tests:
        try:
            result = test()
            if result:
                passed += 1
            else:
                failed += 1
                errors.append((test.__name__, "Test returned False"))
        except AssertionError as e:
            failed += 1
            errors.append((test.__name__, f"Assertion failed: {e}"))
        except Exception as e:
            failed += 1
            errors.append((test.__name__, f"Exception: {e}"))

    print(f"Passed: {passed}/{len(tests)}")
    print(f"Failed: {failed}/{len(tests)}")
    if errors:
        for name, error in errors:
            print(f"  - {name}: {error}")
    return failed == 0


if __name__ == "__main__":
    success = run_all_tests()
    raise SystemExit(0 if success else 1)
