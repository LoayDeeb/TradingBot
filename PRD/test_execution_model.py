import math

from config import EXECUTION
from execution_model import apply_execution_model, adjust_rr_for_commission


def test_spread_and_slippage_applied():
    """Entry/SL are adjusted for spread and slippage."""
    original = (
        EXECUTION.spread_model,
        EXECUTION.fixed_spread_pips,
        EXECUTION.slippage_model,
        EXECUTION.slippage_atr_mult,
    )

    try:
        EXECUTION.spread_model = "fixed"
        EXECUTION.fixed_spread_pips = 2.0
        EXECUTION.slippage_model = "fixed"
        EXECUTION.slippage_atr_mult = 0.0

        price = 100.0
        long_price = apply_execution_model(price, 1, symbol=None)
        short_price = apply_execution_model(price, -1, symbol=None)

        # With price=100, inferred pip_size=0.01:
        # spread=0.02 -> half spread=0.01, slippage=0.02
        expected_long = 100.0 + 0.01 + 0.02
        expected_short = 100.0 - 0.01 - 0.02

        assert math.isclose(long_price, expected_long, rel_tol=0.0, abs_tol=1e-9)
        assert math.isclose(short_price, expected_short, rel_tol=0.0, abs_tol=1e-9)
    finally:
        (
            EXECUTION.spread_model,
            EXECUTION.fixed_spread_pips,
            EXECUTION.slippage_model,
            EXECUTION.slippage_atr_mult,
        ) = original

    print("PASSED: spread/slippage adjustments applied")
    return True


def test_commission_adjusts_rr():
    """Commission reduces RR as expected."""
    original_commission = EXECUTION.commission_per_lot
    try:
        EXECUTION.commission_per_lot = 10.0
        rr = adjust_rr_for_commission(
            entry=100.0,
            stop_loss=99.0,
            take_profit=102.0,
            position_size=1.0,
            pip_value=10.0,
            pip_size=0.01,
        )
        assert rr < 2.0, f"RR should be reduced by commission, got {rr}"
        assert rr > 1.9, f"RR reduction should be small, got {rr}"
    finally:
        EXECUTION.commission_per_lot = original_commission

    print("PASSED: commission adjusts RR")
    return True


def run_all_tests():
    tests = [
        test_spread_and_slippage_applied,
        test_commission_adjusts_rr,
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
