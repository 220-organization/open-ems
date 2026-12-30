"""
Display SoC from battery voltage, for Deye sites whose BMS does not report SoC reliably.

The MDS inverters send no SoC register for days at a time, and the Deye station summary then
reads 0 %. Their pack voltage is always present, so SoC is a linear estimate over the pack range.
It is display only: charge and discharge commands keep reading the SoC reported by Deye.
"""

from __future__ import annotations

from typing import Optional

# (empty V, full V) of the MDS packs.
_MDS_RANGE_V: tuple[float, float] = (680.0, 790.0)

VOLTAGE_SOC_RANGE_V: dict[str, tuple[float, float]] = {
    sn: _MDS_RANGE_V
    for sn in (
        "2605200547",
        "2605200566",
        "2605200572",
        "2607020731",
        "2607054417",
        "2607054423",
        "2607054433",
        "2607190936",
    )
}

# A disconnected pack reads about 0 V. That is a missing reading, not an empty battery.
_MIN_PLAUSIBLE_V = 40.0


def uses_voltage_soc(device_sn: str) -> bool:
    return (device_sn or "").strip() in VOLTAGE_SOC_RANGE_V


def soc_percent_from_voltage(device_sn: str, voltage_v: Optional[float]) -> Optional[float]:
    """SoC 0..100 % for a voltage-based serial. None for other serials or without a reading."""
    limits = VOLTAGE_SOC_RANGE_V.get((device_sn or "").strip())
    if limits is None or voltage_v is None or not voltage_v >= _MIN_PLAUSIBLE_V:
        return None
    empty_v, full_v = limits
    return min(100.0, max(0.0, (float(voltage_v) - empty_v) / (full_v - empty_v) * 100.0))


def stored_soc_percent_for_snapshot(
    device_sn: str,
    reported_soc: Optional[float],
    voltage_v: Optional[float],
) -> Optional[float]:
    """SoC to persist for charts. Voltage-only packs ignore the Deye SoC register."""
    if uses_voltage_soc(device_sn):
        return soc_percent_from_voltage(device_sn, voltage_v)
    return reported_soc
