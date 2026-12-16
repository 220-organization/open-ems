"""Public plant list + aggregated power-flow."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.plant_service import get_plant_power_flow, list_enabled_plants_public

router = APIRouter(prefix="/api/plants", tags=["plants"])

_NO_STORE_CACHE = {"Cache-Control": "no-store"}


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
