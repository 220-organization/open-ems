"""Hourly EV kWh reconstruction from in-progress 220-km jobs."""

from datetime import date, datetime, timezone

from app.ev_port_power_service import (
    hourly_ev_kwh_from_station_jobs,
    merge_hourly_ev_kwh,
)


def test_reconstructs_active_job_across_kyiv_hours():
    # 11:28 UTC = 13:28 Europe/Kyiv on 2026-12-28.
    raw = [
        {
            "number": "2026",
            "job": {
                "state": "IN_PROGRESS",
                "startedOn": "2026-12-28T11:28:00+00:00",
                "durationS": 1920,
                "chargedWtH": 32000,
                "powerWt": 30000,
            },
        },
        {"number": "2025", "job": None},
    ]
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    hours = hourly_ev_kwh_from_station_jobs(
        raw, {"2026", "2025"}, date(2026, 12, 28), now=now
    )
    # Session covers 13:28–14:00 Kyiv: all energy lands in hour index 13 (14:00 label / 13:00–14:00).
    assert hours[12] == 0.0
    assert abs(hours[13] - 32.0) < 1e-6
    assert hours[14] == 0.0


def test_merge_prefers_larger_sample_or_reconstruction():
    sampled = [None] * 24
    sampled[13] = 1.5
    recon = [0.0] * 24
    recon[13] = 4.0
    recon[14] = 2.0
    merged = merge_hourly_ev_kwh(sampled, recon)
    assert merged[13] == 4.0
    assert merged[14] == 2.0
    assert merged[0] is None
