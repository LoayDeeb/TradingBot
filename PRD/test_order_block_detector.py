import pandas as pd

from config import OBType, ORDER_BLOCK
from order_block_detector import detect_order_blocks, get_best_order_blocks, OrderBlock, order_blocks_to_df
from zone_registry import ZoneRegistry


def _create_ohlc(num_bars=10, base_price=100.0) -> pd.DataFrame:
    rows = []
    for i in range(num_bars):
        open_price = base_price + i
        rows.append(
            {
                "open": open_price,
                "high": open_price + 1.0,
                "low": open_price - 1.0,
                "close": open_price + 0.5,
            }
        )
    return pd.DataFrame(rows)


def test_detect_order_blocks_filters_by_direction_and_lookback():
    ohlc = _create_ohlc(num_bars=10, base_price=100.0)
    ob_df = pd.DataFrame(
        [
            {"OB": 1, "Top": 101.0, "Bottom": 100.0},
            {"OB": 1, "Top": 103.0, "Bottom": 102.0},
            {"OB": 1, "Top": 108.0, "Bottom": 107.0},
            {"OB": -1, "Top": 104.0, "Bottom": 103.0},
        ],
        index=[1, 3, 8, 4],
    )

    obs = detect_order_blocks(
        ohlc,
        swing_hl=None,
        direction=1,
        displacement_start_idx=6,
        lookback=4,
        order_blocks_df=ob_df,
    )

    assert len(obs) == 1
    assert obs[0].index == 3


def test_get_best_order_blocks_extreme_and_touch_exclusion():
    ohlc = _create_ohlc(num_bars=10, base_price=100.0)
    ohlc.loc[6:8, "low"] = 106.5
    ohlc.loc[6:8, "high"] = 107.5
    ohlc.loc[9, "low"] = 104.5
    ohlc.loc[9, "high"] = 105.5

    ob_df = pd.DataFrame(
        [{"OB": 1, "Top": 105.0, "Bottom": 104.0}],
        index=[5],
    )

    obs = get_best_order_blocks(
        ohlc,
        swing_hl=None,
        direction=1,
        displacement_start_idx=6,
        current_price=104.8,
        atr=1.0,
        order_blocks_df=ob_df,
        current_bar_index=9,
    )

    assert len(obs) == 1
    ob = obs[0]
    assert ob.ob_type == OBType.EXTREME
    assert ob.touches == 0
    assert ob.score >= ORDER_BLOCK.regular_base_score


def test_zone_registry_dedup_blocks_repeat_signals():
    ohlc = _create_ohlc(num_bars=10, base_price=100.0)
    ob_df = pd.DataFrame(
        [{"OB": 1, "Top": 105.0, "Bottom": 104.0}],
        index=[5],
    )

    zone_registry = ZoneRegistry()
    first = get_best_order_blocks(
        ohlc,
        swing_hl=None,
        direction=1,
        displacement_start_idx=6,
        current_price=104.8,
        atr=1.0,
        order_blocks_df=ob_df,
        zone_registry=zone_registry,
        current_bar_index=9,
    )
    assert len(first) == 1

    zone_id = "ob:1:5:105.00000:104.00000"
    zone_registry.mark_signaled(zone_id, 9)

    second = get_best_order_blocks(
        ohlc,
        swing_hl=None,
        direction=1,
        displacement_start_idx=6,
        current_price=104.8,
        atr=1.0,
        order_blocks_df=ob_df,
        zone_registry=zone_registry,
        current_bar_index=9,
    )
    assert second == []


def test_order_blocks_to_df_includes_zone_id():
    ob = OrderBlock(
        index=5,
        top=105.0,
        bottom=104.0,
        direction=1,
        ob_type=OBType.REGULAR,
        score=0.6,
        touches=0,
        is_mitigated=False,
        displacement_index=6,
        mitigated_index=None,
        broken_index=None,
    )
    df = order_blocks_to_df([ob])
    assert "ZoneId" in df.columns
    assert df.iloc[0]["ZoneId"] == "ob:1:5:105.00000:104.00000"
