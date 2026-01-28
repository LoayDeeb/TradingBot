from dataclasses import dataclass
from typing import Dict, Optional
import math


@dataclass(frozen=True)
class InstrumentMeta:
    pip_size: float
    price_decimals: int
    min_lot: float
    max_lot: float
    lot_step: float
    contract_size: float
    tick_size: float
    asset_class: str


INSTRUMENTS: Dict[str, InstrumentMeta] = {
    "EURUSD": InstrumentMeta(
        pip_size=0.0001,
        price_decimals=5,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=100000.0,
        tick_size=0.00001,
        asset_class="forex",
    ),
    "GBPUSD": InstrumentMeta(
        pip_size=0.0001,
        price_decimals=5,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=100000.0,
        tick_size=0.00001,
        asset_class="forex",
    ),
    "USDJPY": InstrumentMeta(
        pip_size=0.01,
        price_decimals=3,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=100000.0,
        tick_size=0.001,
        asset_class="forex",
    ),
    "XAUUSD": InstrumentMeta(
        pip_size=0.01,
        price_decimals=2,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=100.0,
        tick_size=0.01,
        asset_class="metals",
    ),
    "XAGUSD": InstrumentMeta(
        pip_size=0.01,
        price_decimals=2,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=5000.0,
        tick_size=0.01,
        asset_class="metals",
    ),
    "US30": InstrumentMeta(
        pip_size=1.0,
        price_decimals=1,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=1.0,
        tick_size=1.0,
        asset_class="indices",
    ),
    "US100": InstrumentMeta(
        pip_size=1.0,
        price_decimals=1,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=1.0,
        tick_size=1.0,
        asset_class="indices",
    ),
    "US500": InstrumentMeta(
        pip_size=1.0,
        price_decimals=1,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=1.0,
        tick_size=1.0,
        asset_class="indices",
    ),
    "US30_SPOT": InstrumentMeta(
        pip_size=1.0,
        price_decimals=1,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=1.0,
        tick_size=1.0,
        asset_class="indices",
    ),
    "US100_Spot": InstrumentMeta(
        pip_size=1.0,
        price_decimals=1,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=1.0,
        tick_size=1.0,
        asset_class="indices",
    ),
    "US500_SPOT": InstrumentMeta(
        pip_size=1.0,
        price_decimals=1,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=1.0,
        tick_size=1.0,
        asset_class="indices",
    ),
    "GER30_SPOT": InstrumentMeta(
        pip_size=1.0,
        price_decimals=1,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=1.0,
        tick_size=1.0,
        asset_class="indices",
    ),
    "USOIL_SPOT": InstrumentMeta(
        pip_size=0.01,
        price_decimals=2,
        min_lot=0.01,
        max_lot=100.0,
        lot_step=0.01,
        contract_size=1000.0,
        tick_size=0.01,
        asset_class="commodities",
    ),
}


def _normalize_symbol(symbol: Optional[str]) -> Optional[str]:
    return symbol if symbol else None


# Build case-insensitive lookup map
_INSTRUMENTS_NORMALIZED = {key.upper(): key for key in INSTRUMENTS}


def get_instrument_meta(symbol: Optional[str]) -> Optional[InstrumentMeta]:
    if not symbol:
        return None
    # Try exact match first, then case-insensitive
    if symbol in INSTRUMENTS:
        return INSTRUMENTS[symbol]
    canonical = _INSTRUMENTS_NORMALIZED.get(symbol.upper())
    if canonical:
        return INSTRUMENTS[canonical]
    return None


def _step_decimals(step: float) -> int:
    if step <= 0:
        return 2
    step_str = f"{step:.10f}".rstrip("0").rstrip(".")
    if "." in step_str:
        return len(step_str.split(".")[1])
    return 0


def round_price(symbol: Optional[str], price: float) -> float:
    meta = get_instrument_meta(symbol)
    if meta is None:
        return price
    return round(price, meta.price_decimals)


def round_lot(symbol: Optional[str], lot: float, round_down: bool = True) -> float:
    meta = get_instrument_meta(symbol)
    if meta is None:
        return round(lot, 2)

    step = meta.lot_step if meta.lot_step > 0 else 0.01
    if round_down:
        rounded = math.floor(lot / step) * step
    else:
        rounded = round(lot / step) * step
    decimals = _step_decimals(step)
    return round(rounded, decimals)


def clamp_lot(symbol: Optional[str], lot: float) -> float:
    meta = get_instrument_meta(symbol)
    if meta is None:
        return lot
    return max(min(lot, meta.max_lot), meta.min_lot)
