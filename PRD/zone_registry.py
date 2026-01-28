from dataclasses import dataclass
from typing import Optional, Dict

from config import ZONE_REGISTRY


@dataclass
class ZoneState:
    zone_id: str
    zone_type: str
    direction: int
    top: float
    bottom: float
    formed_index: int
    touches: int
    mitigated_index: Optional[int]
    broken_index: Optional[int]
    last_signaled_at: Optional[int]


def _index_before(index_value: Optional[object], current_bar: Optional[object]) -> bool:
    if index_value is None or current_bar is None:
        return False
    try:
        if hasattr(index_value, "timestamp") and hasattr(current_bar, "timestamp"):
            return index_value <= current_bar
    except Exception:
        return False
    try:
        return int(index_value) <= int(current_bar)
    except (TypeError, ValueError):
        return False


class ZoneRegistry:
    def __init__(self) -> None:
        self._zones: Dict[str, ZoneState] = {}
        self._signal_counts: Dict[str, int] = {}

    def upsert_zone(self, zone: ZoneState) -> None:
        existing = self._zones.get(zone.zone_id)
        if existing is None:
            self._zones[zone.zone_id] = zone
            self._signal_counts[zone.zone_id] = 0
            return

        existing.top = zone.top
        existing.bottom = zone.bottom
        existing.direction = zone.direction
        existing.zone_type = zone.zone_type
        existing.touches = max(existing.touches, zone.touches)

        if zone.mitigated_index is not None:
            existing.mitigated_index = zone.mitigated_index
        if zone.broken_index is not None:
            existing.broken_index = zone.broken_index

        try:
            existing.formed_index = min(int(existing.formed_index), int(zone.formed_index))
        except (TypeError, ValueError):
            existing.formed_index = zone.formed_index

    def is_zone_valid(self, zone_id: str, current_bar: Optional[int]) -> bool:
        zone = self._zones.get(zone_id)
        if zone is None:
            return False

        if _index_before(zone.broken_index, current_bar):
            return False
        if _index_before(zone.mitigated_index, current_bar):
            return False

        count = self._signal_counts.get(zone_id, 0)
        if count >= ZONE_REGISTRY.max_signals_per_zone:
            return False

        if current_bar is not None:
            if zone.last_signaled_at is not None:
                try:
                    last = int(zone.last_signaled_at)
                    if current_bar - last < ZONE_REGISTRY.cooldown_bars:
                        return False
                except (TypeError, ValueError):
                    pass

            try:
                formed = int(zone.formed_index)
                if current_bar - formed > ZONE_REGISTRY.zone_ttl_bars:
                    return False
            except (TypeError, ValueError):
                pass

        return True

    def mark_signaled(self, zone_id: str, current_bar: int) -> None:
        zone = self._zones.get(zone_id)
        if zone is None:
            return
        self._signal_counts[zone_id] = self._signal_counts.get(zone_id, 0) + 1
        zone.last_signaled_at = current_bar
