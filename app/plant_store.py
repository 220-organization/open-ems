"""CRUD for plants (named multi-source groups)."""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Plant, PlantMember

_ALLOWED_PROVIDERS = frozenset({"deye", "huawei", "ubetter", "gridlab", "ev"})


def member_to_dict(row: PlantMember) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "provider": row.provider,
        "sourceId": row.source_id,
        "label": row.label or "",
        "capacityKwh": row.capacity_kwh,
    }


def plant_to_dict(row: Plant, *, include_members: bool = True) -> dict[str, Any]:
    members = []
    if include_members and getattr(row, "members", None) is not None:
        members = [member_to_dict(m) for m in row.members]
    elif include_members:
        members = []
    return {
        "id": int(row.id),
        "name": row.name,
        "enabled": bool(row.enabled),
        "sortOrder": int(row.sort_order or 0),
        "memberCount": len(members) if include_members else None,
        "members": members if include_members else None,
        "createdAt": row.created_at.isoformat() if row.created_at else None,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
    }


async def list_plants(
    db: AsyncSession,
    *,
    enabled_only: bool = False,
    include_members: bool = True,
) -> list[dict[str, Any]]:
    stmt = select(Plant).order_by(Plant.sort_order.asc(), Plant.id.asc())
    if enabled_only:
        stmt = stmt.where(Plant.enabled.is_(True))
    if include_members:
        stmt = stmt.options(selectinload(Plant.members))
    result = await db.execute(stmt)
    rows = list(result.scalars().unique().all())
    out: list[dict[str, Any]] = []
    for row in rows:
        # When relationship not loaded, count via members attr if present
        if include_members and not hasattr(row, "members"):
            row.members = []  # type: ignore[attr-defined]
        out.append(plant_to_dict(row, include_members=include_members))
    return out


async def get_plant(
    db: AsyncSession,
    plant_id: int,
    *,
    include_members: bool = True,
) -> Optional[Plant]:
    stmt = select(Plant).where(Plant.id == int(plant_id))
    if include_members:
        stmt = stmt.options(selectinload(Plant.members))
    result = await db.execute(stmt)
    return result.scalars().unique().first()


def _normalize_members(raw_members: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep known providers, including 220-km.com EV ports (`ev`)."""
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for raw in raw_members or []:
        if not isinstance(raw, dict):
            continue
        provider = str(raw.get("provider") or "").strip().lower()
        source_id = str(raw.get("sourceId") or raw.get("source_id") or "").strip()
        if provider not in _ALLOWED_PROVIDERS or not source_id:
            continue
        key = (provider, source_id)
        if key in seen:
            continue
        seen.add(key)
        label = str(raw.get("label") or "").strip()
        capacity = raw.get("capacityKwh")
        if capacity is None:
            capacity = raw.get("capacity_kwh")
        cap_f: Optional[float]
        try:
            cap_f = float(capacity) if capacity is not None and str(capacity).strip() != "" else None
        except (TypeError, ValueError):
            cap_f = None
        if cap_f is not None and (cap_f != cap_f or cap_f <= 0):
            cap_f = None
        out.append(
            {
                "provider": provider,
                "source_id": source_id,
                "label": label or source_id,
                "capacity_kwh": cap_f,
            }
        )
    return out


async def create_plant(
    db: AsyncSession,
    *,
    name: str,
    enabled: bool = True,
    sort_order: int = 0,
    members: Optional[list[dict[str, Any]]] = None,
) -> Plant:
    row = Plant(
        name=str(name or "").strip() or "Plant",
        enabled=bool(enabled),
        sort_order=int(sort_order or 0),
    )
    db.add(row)
    await db.flush()
    for m in _normalize_members(members or []):
        db.add(
            PlantMember(
                plant_id=row.id,
                provider=m["provider"],
                source_id=m["source_id"],
                label=m["label"],
                capacity_kwh=m["capacity_kwh"],
            )
        )
    await db.commit()
    return await get_plant(db, int(row.id), include_members=True)  # type: ignore[return-value]


async def update_plant(
    db: AsyncSession,
    row: Plant,
    *,
    name: Optional[str] = None,
    enabled: Optional[bool] = None,
    sort_order: Optional[int] = None,
    members: Optional[list[dict[str, Any]]] = None,
) -> Plant:
    if name is not None:
        row.name = str(name).strip() or row.name
    if enabled is not None:
        row.enabled = bool(enabled)
    if sort_order is not None:
        row.sort_order = int(sort_order)
    if members is not None:
        await db.execute(delete(PlantMember).where(PlantMember.plant_id == row.id))
        await db.flush()
        for m in _normalize_members(members):
            db.add(
                PlantMember(
                    plant_id=row.id,
                    provider=m["provider"],
                    source_id=m["source_id"],
                    label=m["label"],
                    capacity_kwh=m["capacity_kwh"],
                )
            )
    await db.commit()
    db.expire(row, ["members"])
    return await get_plant(db, int(row.id), include_members=True)  # type: ignore[return-value]


async def delete_plant(db: AsyncSession, row: Plant) -> None:
    await db.delete(row)
    await db.commit()
