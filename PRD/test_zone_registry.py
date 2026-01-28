from config import ZONE_REGISTRY
from zone_registry import ZoneRegistry, ZoneState


def _make_zone(
    zone_id: str,
    formed_index: int = 0,
    mitigated_index=None,
    broken_index=None,
    zone_type: str = "ob",
) -> ZoneState:
    return ZoneState(
        zone_id=zone_id,
        zone_type=zone_type,
        direction=1,
        top=105.0,
        bottom=104.0,
        formed_index=formed_index,
        touches=0,
        mitigated_index=mitigated_index,
        broken_index=broken_index,
        last_signaled_at=None,
    )


def test_zone_registry_ttl_expires_zone():
    registry = ZoneRegistry()
    zone_id = "ob:1:5:105.00000:104.00000"
    registry.upsert_zone(_make_zone(zone_id, formed_index=0))

    assert registry.is_zone_valid(zone_id, ZONE_REGISTRY.zone_ttl_bars) is True
    assert registry.is_zone_valid(zone_id, ZONE_REGISTRY.zone_ttl_bars + 1) is False


def test_zone_registry_cooldown_blocks_repeat_signals():
    registry = ZoneRegistry()
    zone_id = "ob:1:5:105.00000:104.00000"
    registry.upsert_zone(_make_zone(zone_id, formed_index=0))

    original_max = ZONE_REGISTRY.max_signals_per_zone
    ZONE_REGISTRY.max_signals_per_zone = 2
    try:
        registry.mark_signaled(zone_id, 10)
        assert registry.is_zone_valid(
            zone_id, 10 + ZONE_REGISTRY.cooldown_bars - 1
        ) is False
        assert registry.is_zone_valid(
            zone_id, 10 + ZONE_REGISTRY.cooldown_bars
        ) is True

        registry.mark_signaled(zone_id, 10 + ZONE_REGISTRY.cooldown_bars)
        assert registry.is_zone_valid(
            zone_id, 10 + ZONE_REGISTRY.cooldown_bars + 1
        ) is False
    finally:
        ZONE_REGISTRY.max_signals_per_zone = original_max


def test_zone_registry_dedup_max_signals():
    registry = ZoneRegistry()
    zone_id = "ob:1:5:105.00000:104.00000"
    registry.upsert_zone(_make_zone(zone_id, formed_index=0))

    original_max = ZONE_REGISTRY.max_signals_per_zone
    ZONE_REGISTRY.max_signals_per_zone = 1
    try:
        assert registry.is_zone_valid(zone_id, 1) is True
        registry.mark_signaled(zone_id, 1)
        assert registry.is_zone_valid(zone_id, 2) is False
    finally:
        ZONE_REGISTRY.max_signals_per_zone = original_max


def test_zone_registry_blocks_mitigated_zone():
    registry = ZoneRegistry()
    zone_id = "fvg:1:5:105.00000:104.00000"
    registry.upsert_zone(
        _make_zone(zone_id, formed_index=0, mitigated_index=5, zone_type="fvg")
    )

    assert registry.is_zone_valid(zone_id, 4) is True
    assert registry.is_zone_valid(zone_id, 5) is False
