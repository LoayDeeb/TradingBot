from dataclasses import dataclass
from typing import Dict, Optional, Tuple
import logging
import threading

import pandas as pd

from config import FEATURE_CACHE

logger = logging.getLogger(__name__)


@dataclass
class CachedFeatures:
    swing_hl: pd.DataFrame
    bos_choch: pd.DataFrame
    order_blocks: pd.DataFrame
    fvg: pd.DataFrame
    liquidity: pd.DataFrame


@dataclass
class _CacheEntry:
    features: CachedFeatures
    last_bar_time: pd.Timestamp


class FeatureCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: Dict[Tuple[str, str, pd.Timestamp], _CacheEntry] = {}

    def get(
        self,
        symbol: str,
        timeframe: str,
        last_bar_time: pd.Timestamp,
    ) -> Optional[CachedFeatures]:
        if not FEATURE_CACHE.enabled:
            return None

        key = self._make_key(symbol, timeframe, last_bar_time)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None

            if self._is_expired(entry, last_bar_time, timeframe):
                self._entries.pop(key, None)
                return None

            return entry.features

    def set(
        self,
        symbol: str,
        timeframe: str,
        last_bar_time: pd.Timestamp,
        features: CachedFeatures,
    ) -> None:
        if not FEATURE_CACHE.enabled:
            return

        key = self._make_key(symbol, timeframe, last_bar_time)
        with self._lock:
            self._entries[key] = _CacheEntry(features=features, last_bar_time=last_bar_time)
            self._prune(symbol, timeframe, last_bar_time)
            self._enforce_max_entries()

    def _make_key(
        self,
        symbol: str,
        timeframe: str,
        last_bar_time: pd.Timestamp,
    ) -> Tuple[str, str, pd.Timestamp]:
        return (symbol.upper(), timeframe, last_bar_time)

    def _is_expired(
        self,
        entry: _CacheEntry,
        current_last_bar_time: pd.Timestamp,
        timeframe: str,
    ) -> bool:
        max_age = _max_age_seconds(timeframe)
        if max_age is None:
            return False
        age_seconds = (current_last_bar_time - entry.last_bar_time).total_seconds()
        return age_seconds > max_age

    def _prune(self, symbol: str, timeframe: str, last_bar_time: pd.Timestamp) -> None:
        max_age = _max_age_seconds(timeframe)
        if max_age is None:
            return
        cutoff = last_bar_time - pd.Timedelta(seconds=max_age)
        stale_keys = [
            key for key, entry in self._entries.items()
            if key[0] == symbol.upper()
            and key[1] == timeframe
            and entry.last_bar_time < cutoff
        ]
        for key in stale_keys:
            self._entries.pop(key, None)

    def _enforce_max_entries(self) -> None:
        max_entries = FEATURE_CACHE.max_entries
        if max_entries <= 0:
            self._entries.clear()
            return
        if len(self._entries) <= max_entries:
            return

        sorted_items = sorted(self._entries.items(), key=lambda item: item[1].last_bar_time)
        excess = len(sorted_items) - max_entries
        for i in range(excess):
            key, _ = sorted_items[i]
            self._entries.pop(key, None)


def _max_age_seconds(timeframe: str) -> Optional[int]:
    if FEATURE_CACHE.ttl_bars <= 0:
        return None
    seconds_per_bar = _timeframe_seconds(timeframe)
    if seconds_per_bar is None:
        return None
    return FEATURE_CACHE.ttl_bars * seconds_per_bar


def _timeframe_seconds(timeframe: str) -> Optional[int]:
    if not timeframe:
        return None
    unit = timeframe[0].upper()
    try:
        value = int(timeframe[1:])
    except ValueError:
        return None
    if unit == "M":
        return value * 60
    if unit == "H":
        return value * 3600
    if unit == "D":
        return value * 86400
    return None


FEATURE_CACHE_STORE = FeatureCache()


def extract_last_bar_time(ohlc: pd.DataFrame) -> Optional[pd.Timestamp]:
    if ohlc is None or ohlc.empty:
        return None
    if "time" in ohlc.columns:
        last_time = ohlc["time"].iloc[-1]
    else:
        last_time = ohlc.index[-1]
    if pd.isna(last_time):
        return None
    return pd.to_datetime(last_time, utc=True)
