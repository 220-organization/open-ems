"""Public plant list + aggregated power-flow."""

from __future__ import annotations

from datetime import date as date_cls
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.plant_service import (
    get_plant_power_flow,
    get_plant_soc_history_day,
    get_plant_soc_history_totals,
    list_enabled_plants_public,
)

SocHistoryPeriod = Literal["day", "month", "year"]

router = APIRouter(prefix="/api/plants", tags=["plants"])

_NO_STORE_CACHE = {"Cache-Control": "no-store"}
logger = logging.getLogger(__name__)


@router.get("")
async def list_plants_route(db: AsyncSession = Depends(get_db)):
    items = await list_enabled_plants_public(db)
    return JSONResponse(content={"items": items}, headers=_NO_STORE_CACHE)


@router.get("/{plant_id}/power-flow")
async def plant_power_flow_route(plant_id: int, db: AsyncSession = Depends(get_db)):
    body = await get_plant_power_flow(db, plant_id)
    if body.get("reason") == "not_found":
        raise HTTPException(status_code=404, detail="plant not found")
    return JSONResponse(content=body, headers=_NO_STORE_CACHE)


@router.get("/{plant_id}/soc-history-day")
async def plant_soc_history_day_route(
    plant_id: int,
    date: str = Query(
        ...,
        min_length=10,
        max_length=10,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Calendar day YYYY-MM-DD (Europe/Kyiv boundaries)",
    ),
    db: AsyncSession = Depends(get_db),
):
    """Aggregated SoC / grid / PV / load for a plant (sum energy, capacity-weighted SoC)."""
    try:
        trade_day = date_cls.fromisoformat(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc
    try:
        body = await get_plant_soc_history_day(db, plant_id, trade_day)
    except Exception as exc:
        logger.exception(
            "GET /api/plants/%s/soc-history-day — failed: %s", plant_id, exc
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if body.get("reason") == "not_found":
        raise HTTPException(status_code=404, detail="plant not found")
    return JSONResponse(content=body, headers=_NO_STORE_CACHE)


@router.get("/{plant_id}/soc-history-totals")
async def plant_soc_history_totals_route(
    plant_id: int,
    period: SocHistoryPeriod = Query(
        "day",
        description="Aggregation period: day, month, or year (Kyiv calendar boundaries).",
    ),
    date: str = Query(
        ...,
        min_length=10,
        max_length=10,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Anchor calendar day YYYY-MM-DD (Kyiv).",
    ),
    db: AsyncSession = Depends(get_db),
):
    """Aggregated consumption / PV / grid-import totals for a plant period."""
    try:
        anchor_day = date_cls.fromisoformat(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc
    try:
        body = await get_plant_soc_history_totals(db, plant_id, period, anchor_day)
    except Exception as exc:
        logger.exception(
            "GET /api/plants/%s/soc-history-totals — failed: %s", plant_id, exc
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if body.get("reason") == "not_found":
        raise HTTPException(status_code=404, detail="plant not found")
    return JSONResponse(content=body, headers=_NO_STORE_CACHE)
