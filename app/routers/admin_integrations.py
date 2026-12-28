"""Admin CRUD: Ubetter Open API tenants + plants (multi-source groups)."""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin_auth import require_admin_token
from app.db import get_db
from app.deye_api import deye_configured, list_inverter_devices
from app.gridlab_api import gridlab_configured
from app.huawei_api import huawei_configured, list_stations
from app.plant_store import (
    create_plant,
    delete_plant,
    get_plant,
    list_plants,
    plant_to_dict,
    update_plant,
)
from app import settings
from app.ubetter_account_store import (
    account_to_public_dict,
    create_ubetter_account,
    delete_ubetter_account,
    get_ubetter_account,
    list_ubetter_accounts,
    update_ubetter_account,
)
from app.ubetter_api import (
    UbetterAccountConfig,
    UbetterAuthError,
    UbetterSession,
    invalidate_ubetter_runtime_cache,
    list_devices,
    ubetter_configured,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin-integrations"])


class UbetterAccountCreateBody(BaseModel):
    key: str = Field(..., min_length=1, max_length=64)
    username: str = Field(..., min_length=1, max_length=128)
    tenantUsername: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1, max_length=256)
    baseUrl: Optional[str] = Field(None, max_length=512)
    enabled: bool = True


class UbetterAccountUpdateBody(BaseModel):
    key: Optional[str] = Field(None, min_length=1, max_length=64)
    username: Optional[str] = Field(None, min_length=1, max_length=128)
    tenantUsername: Optional[str] = Field(None, min_length=1, max_length=128)
    password: Optional[str] = Field(None, max_length=256)
    baseUrl: Optional[str] = Field(None, max_length=512)
    clearBaseUrl: bool = False
    enabled: Optional[bool] = None


class PlantMemberBody(BaseModel):
    provider: str = Field(..., min_length=1, max_length=16)
    sourceId: str = Field(..., min_length=1, max_length=128)
    label: str = Field("", max_length=200)
    capacityKwh: Optional[float] = Field(None, gt=0, le=100_000)


class PlantCreateBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    enabled: bool = True
    sortOrder: int = Field(0, ge=-10000, le=10000)
    members: list[PlantMemberBody] = Field(default_factory=list)


class PlantUpdateBody(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    enabled: Optional[bool] = None
    sortOrder: Optional[int] = Field(None, ge=-10000, le=10000)
    members: Optional[list[PlantMemberBody]] = None


def _members_payload(members: Optional[list[PlantMemberBody]]) -> Optional[list[dict[str, Any]]]:
    if members is None:
        return None
    return [
        {
            "provider": m.provider,
            "sourceId": m.sourceId,
            "label": m.label,
            "capacityKwh": m.capacityKwh,
        }
        for m in members
    ]


@router.get("/ubetter-accounts")
async def admin_list_ubetter_accounts(
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    items = await list_ubetter_accounts(db)
    return {"items": items}


@router.post("/ubetter-accounts")
async def admin_create_ubetter_account(
    body: UbetterAccountCreateBody,
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    try:
        row = await create_ubetter_account(
            db,
            key=body.key,
            username=body.username,
            tenant_username=body.tenantUsername,
            password=body.password,
            base_url=body.baseUrl,
            enabled=body.enabled,
        )
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="key already exists") from exc
    invalidate_ubetter_runtime_cache(account_key=row.key)
    return account_to_public_dict(row)


@router.put("/ubetter-accounts/{account_id}")
async def admin_update_ubetter_account(
    account_id: int,
    body: UbetterAccountUpdateBody,
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    row = await get_ubetter_account(db, account_id)
    if row is None:
        raise HTTPException(status_code=404, detail="not found")
    old_key = row.key
    try:
        row = await update_ubetter_account(
            db,
            row,
            key=body.key,
            username=body.username,
            tenant_username=body.tenantUsername,
            password=body.password,
            base_url=body.baseUrl,
            clear_base_url=body.clearBaseUrl,
            enabled=body.enabled,
        )
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="key already exists") from exc
    invalidate_ubetter_runtime_cache(account_key=old_key)
    if row.key != old_key:
        invalidate_ubetter_runtime_cache(account_key=row.key)
    return account_to_public_dict(row)


@router.delete("/ubetter-accounts/{account_id}")
async def admin_delete_ubetter_account(
    account_id: int,
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    row = await get_ubetter_account(db, account_id)
    if row is None:
        raise HTTPException(status_code=404, detail="not found")
    key = await delete_ubetter_account(db, row)
    invalidate_ubetter_runtime_cache(account_key=key)
    return {"ok": True, "key": key}


@router.post("/ubetter-accounts/{account_id}/test")
async def admin_test_ubetter_account(
    account_id: int,
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    row = await get_ubetter_account(db, account_id)
    if row is None:
        raise HTTPException(status_code=404, detail="not found")
    from app.secret_box import decrypt_secret

    try:
        password = decrypt_secret(row.password_enc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="cannot decrypt password") from exc
    base = (row.base_url or "").strip() or settings.UBETTER_BASE_URL
    account = UbetterAccountConfig(
        key=row.key,
        username=row.username,
        password=password,
        tenant_username=row.tenant_username,
        base_url=base.rstrip("/"),
    )
    session = UbetterSession(account)
    tenant_id: Optional[str] = None
    try:
        async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
            _token, tenant_id = await session.ensure_token(client)
            data = await session.request(
                client,
                "GET",
                "/v1/devices",
                params={"page": 1, "size": 50},
            )
    except UbetterAuthError as exc:
        return {
            "ok": False,
            "reason": "auth_failed",
            "detail": str(exc)[:400],
            "tenantId": None,
            "deviceCount": 0,
            "devices": [],
        }
    except Exception as exc:
        logger.exception("Ubetter test login failed for key=%s", row.key)
        return {
            "ok": False,
            "reason": "error",
            "detail": str(exc)[:400],
            "tenantId": None,
            "deviceCount": 0,
            "devices": [],
        }
    items = []
    if isinstance(data, dict):
        raw = data.get("items")
        if isinstance(raw, list):
            items = raw
    elif isinstance(data, list):
        items = data
    devices = []
    for it in items:
        if not isinstance(it, dict):
            continue
        sn = str(it.get("sn") or "").strip()
        if not sn:
            continue
        devices.append(
            {
                "sn": sn,
                "name": str(it.get("name") or "").strip() or sn,
                "online": bool(it.get("online")) if it.get("online") is not None else False,
            }
        )
    return {
        "ok": True,
        "tenantId": tenant_id,
        "deviceCount": len(devices),
        "devices": devices[:20],
    }


@router.get("/plants")
async def admin_list_plants(
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    items = await list_plants(db, enabled_only=False, include_members=True)
    return {"items": items}


@router.post("/plants")
async def admin_create_plant(
    body: PlantCreateBody,
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    row = await create_plant(
        db,
        name=body.name,
        enabled=body.enabled,
        sort_order=body.sortOrder,
        members=_members_payload(body.members),
    )
    return plant_to_dict(row, include_members=True)


@router.put("/plants/{plant_id}")
async def admin_update_plant(
    plant_id: int,
    body: PlantUpdateBody,
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    row = await get_plant(db, plant_id, include_members=True)
    if row is None:
        raise HTTPException(status_code=404, detail="not found")
    row = await update_plant(
        db,
        row,
        name=body.name,
        enabled=body.enabled,
        sort_order=body.sortOrder,
        members=_members_payload(body.members),
    )
    return plant_to_dict(row, include_members=True)


@router.delete("/plants/{plant_id}")
async def admin_delete_plant(
    plant_id: int,
    _: str = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db),
):
    row = await get_plant(db, plant_id, include_members=False)
    if row is None:
        raise HTTPException(status_code=404, detail="not found")
    await delete_plant(db, row)
    return {"ok": True, "id": plant_id}


@router.get("/plant-sources")
async def admin_plant_sources(
    _: str = Depends(require_admin_token),
):
    """Merge vendor device lists for the plant member picker."""
    items: list[dict[str, Any]] = []

    if deye_configured():
        try:
            for row in await list_inverter_devices():
                sn = str(row.get("deviceSn") or "").strip()
                if not sn:
                    continue
                items.append(
                    {
                        "provider": "deye",
                        "sourceId": sn,
                        "label": str(row.get("label") or "").strip() or sn,
                    }
                )
        except Exception:
            logger.exception("admin plant-sources: deye list failed")

    if huawei_configured():
        try:
            for row in await list_stations():
                code = str(row.get("stationCode") or "").strip()
                if not code:
                    continue
                items.append(
                    {
                        "provider": "huawei",
                        "sourceId": code,
                        "label": str(row.get("stationName") or "").strip() or code,
                    }
                )
        except Exception:
            logger.exception("admin plant-sources: huawei list failed")

    if ubetter_configured():
        try:
            for row in await list_devices():
                sn = str(row.get("sn") or "").strip()
                if not sn:
                    continue
                items.append(
                    {
                        "provider": "ubetter",
                        "sourceId": sn,
                        "label": str(row.get("name") or "").strip() or sn,
                    }
                )
        except Exception:
            logger.exception("admin plant-sources: ubetter list failed")

    if gridlab_configured():
        try:
            from app.gridlab_api import get_status

            status = await get_status(use_cache=True)
            device_id = int(status.get("device_id") or settings.GRIDLAB_DEVICE_ID)
            name = (
                str(status.get("name") or "").strip()
                or f"GridLab BESS {device_id}"
            )
            items.append(
                {
                    "provider": "gridlab",
                    "sourceId": str(device_id),
                    "label": name,
                }
            )
        except Exception:
            logger.exception("admin plant-sources: gridlab list failed")

    try:
        from app.ev_port_catalog import list_ev_port_catalog

        for row in await list_ev_port_catalog():
            number = str(row.get("sourceId") or row.get("number") or "").strip()
            if not number:
                continue
            items.append(
                {
                    "provider": "ev",
                    "sourceId": number,
                    "label": str(row.get("label") or "").strip() or f"#{number}",
                    "address": str(row.get("address") or "").strip(),
                    "location": str(row.get("location") or row.get("address") or "").strip(),
                    "powerWt": row.get("powerWt"),
                    "maxPowerWt": row.get("maxPowerWt"),
                }
            )
    except Exception:
        logger.exception("admin plant-sources: 220-km EV port list failed")

    return {"items": items}
