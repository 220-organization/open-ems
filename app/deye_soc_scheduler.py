"""Background task: persist Deye SoC for all inverters every DEYE_SOC_SNAPSHOT_INTERVAL_SEC."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from app import settings
from app.db import async_session_factory
from app.deye_api import deye_configured
from app.deye_soc_service import backfill_voltage_soc_samples, run_deye_soc_snapshot
from app.oree_dam_service import KYIV

logger = logging.getLogger(__name__)

# One BatteryVoltage history rewrite per Kyiv day, after the live snapshot starts storing it.
_voltage_soc_backfill_day = None


async def deye_soc_snapshot_loop(stop: asyncio.Event) -> None:
    global _voltage_soc_backfill_day
    interval = max(60, settings.DEYE_SOC_SNAPSHOT_INTERVAL_SEC)
    while not stop.is_set():
        if deye_configured():
            try:
                async with async_session_factory() as session:
                    n = await run_deye_soc_snapshot(session)
                    today = datetime.now(KYIV).date()
                    backfilled = 0
                    if _voltage_soc_backfill_day != today:
                        backfilled = await backfill_voltage_soc_samples(session, today)
                        if backfilled:
                            _voltage_soc_backfill_day = today
                    await session.commit()
                if n:
                    logger.info("Deye SoC DB snapshot: %s device row(s) upserted", n)
                else:
                    logger.debug("Deye SoC DB snapshot: no rows (no inverters or SOC unavailable)")
                if backfilled:
                    logger.info("Voltage SoC chart backfill: %s sample row(s) rewritten", backfilled)
            except Exception:
                logger.exception("Deye SoC DB snapshot failed")
        else:
            logger.debug("Deye SoC snapshot skipped: DEYE_* not configured")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return
        except asyncio.TimeoutError:
            pass
