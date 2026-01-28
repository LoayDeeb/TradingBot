from datetime import datetime, timedelta, timezone

from config import RISK_LIMITS
from risk_limits import RiskGuard


def _snapshot_limits():
    return (
        RISK_LIMITS.max_daily_loss_r,
        RISK_LIMITS.max_consecutive_losses,
        RISK_LIMITS.max_open_trades_per_symbol,
        RISK_LIMITS.cooldown_minutes,
    )


def _restore_limits(snapshot):
    (
        RISK_LIMITS.max_daily_loss_r,
        RISK_LIMITS.max_consecutive_losses,
        RISK_LIMITS.max_open_trades_per_symbol,
        RISK_LIMITS.cooldown_minutes,
    ) = snapshot


def test_daily_loss_blocks_trading():
    """Max daily loss should block new trades."""
    snapshot = _snapshot_limits()
    now = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)
    guard = RiskGuard(now_fn=lambda: now)

    try:
        guard.reset()
        RISK_LIMITS.max_daily_loss_r = 1.0
        RISK_LIMITS.max_consecutive_losses = 0
        RISK_LIMITS.max_open_trades_per_symbol = 0
        RISK_LIMITS.cooldown_minutes = 0

        guard.record_trade_close("XAUUSD", -1.2)
        allowed, details = guard.check("XAUUSD")
        assert not allowed, "Expected daily loss to block trades"
        assert details.get("reason") == "daily_loss", f"Expected daily_loss, got {details.get('reason')}"
    finally:
        _restore_limits(snapshot)

    print("PASSED: daily loss blocks trading")
    return True


def test_open_trade_limit_blocks():
    """Max open trades per symbol should block new trades."""
    snapshot = _snapshot_limits()
    now = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)
    guard = RiskGuard(now_fn=lambda: now)

    try:
        guard.reset()
        RISK_LIMITS.max_daily_loss_r = 0
        RISK_LIMITS.max_consecutive_losses = 0
        RISK_LIMITS.max_open_trades_per_symbol = 1
        RISK_LIMITS.cooldown_minutes = 0

        allowed, _ = guard.check("US30")
        assert allowed, "No open trades should allow a new trade"

        guard.record_trade_open("US30")
        allowed, details = guard.check("US30")
        assert not allowed, "Second open trade should be blocked"
        assert details.get("reason") == "open_trades", f"Expected open_trades, got {details.get('reason')}"
    finally:
        _restore_limits(snapshot)

    print("PASSED: open trade limit blocks trading")
    return True


def test_cooldown_blocks_then_expires():
    """Cooldown should block trading and expire after the window."""
    snapshot = _snapshot_limits()
    current = {"now": datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)}
    guard = RiskGuard(now_fn=lambda: current["now"])

    try:
        guard.reset()
        RISK_LIMITS.max_daily_loss_r = 0
        RISK_LIMITS.max_consecutive_losses = 0
        RISK_LIMITS.max_open_trades_per_symbol = 0
        RISK_LIMITS.cooldown_minutes = 30

        guard.record_trade_close("EURUSD", -1.0)
        allowed, details = guard.check("EURUSD")
        assert not allowed, "Cooldown should block trading"
        assert details.get("reason") == "cooldown", f"Expected cooldown, got {details.get('reason')}"

        current["now"] = current["now"] + timedelta(minutes=31)
        allowed, _ = guard.check("EURUSD")
        assert allowed, "Cooldown should expire after window"
    finally:
        _restore_limits(snapshot)

    print("PASSED: cooldown blocks then expires")
    return True


def run_all_tests():
    tests = [
        test_daily_loss_blocks_trading,
        test_open_trade_limit_blocks,
        test_cooldown_blocks_then_expires,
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
