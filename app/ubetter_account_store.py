"""CRUD + in-memory snapshot for Ubetter Open API tenants stored in Postgres."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import settings
from app.db import async_session_factory
from app.models import UbetterAccount
from app.secret_box import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UbetterAccountSnapshot:
    id: int
    key: str
    username: str
    tenant_username: str
    password: str
    base_url: str
    enabled: bool


_snapshot: list[UbetterAccountSnapshot] = []
_snapshot_loaded = False


def get_ubetter_account_snapshot() -> list[UbetterAccountSnapshot]:
    return list(_snapshot)


def snapshot_loaded() -> bool:
    return _snapshot_loaded


def _row_to_snapshot(row: UbetterAccount) -> Optional[UbetterAccountSnapshot]:
    try:
        password = decrypt_secret(row.password_enc)
    except ValueError:
        logger.warning("Ubetter account id=%s key=%s: cannot decrypt password", row.id, row.key)
        return None
    base = (row.base_url or "").strip() or settings.UBETTER_BASE_URL
    return UbetterAccountSnapshot(
        id=int(row.id),
        key=str(row.key or "").strip(),
        username=str(row.username or "").strip(),
        tenant_username=str(row.tenant_username or "").strip(),
        password=password,
        base_url=base.rstrip("/"),
        enabled=bool(row.enabled),
    )


async def refresh_ubetter_account_snapshot(
    db: Optional[AsyncSession] = None,
) -> list[UbetterAccountSnapshot]:
    global _snapshot, _snapshot_loaded
    own_session = db is None
    session = db if db is not None else async_session_factory()
    try:
        if own_session:
            async with session as s:
                result = await s.execute(select(UbetterAccount).order_by(UbetterAccount.id.asc()))
                rows = list(result.scalars().all())
        else:
            result = await session.execute(select(UbetterAccount).order_by(UbetterAccount.id.asc()))
            rows = list(result.scalars().all())
        out: list[UbetterAccountSnapshot] = []
        for row in rows:
            snap = _row_to_snapshot(row)
            if snap is not None:
                out.append(snap)
        _snapshot = out
        _snapshot_loaded = True
        logger.info(
            "Ubetter account snapshot: %s row(s), enabled=%s",
            len(out),
            sum(1 for a in out if a.enabled and a.password),
        )
        return list(out)
    except Exception:
        logger.exception("Failed to refresh Ubetter account snapshot")
        _snapshot_loaded = True
        return list(_snapshot)


def account_to_public_dict(row: UbetterAccount) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "key": row.key,
        "username": row.username,
        "tenantUsername": row.tenant_username,
        "baseUrl": row.base_url,
        "enabled": bool(row.enabled),
        "hasPassword": bool(row.password_enc),
        "createdAt": row.created_at.isoformat() if row.created_at else None,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
    }


async def list_ubetter_accounts(db: AsyncSession) -> list[dict[str, Any]]:
    result = await db.execute(select(UbetterAccount).order_by(UbetterAccount.id.asc()))
    return [account_to_public_dict(row) for row in result.scalars().all()]


async def get_ubetter_account(db: AsyncSession, account_id: int) -> Optional[UbetterAccount]:
    return await db.get(UbetterAccount, int(account_id))


async def create_ubetter_account(
    db: AsyncSession,
    *,
    key: str,
    username: str,
    tenant_username: str,
    password: str,
    base_url: Optional[str] = None,
    enabled: bool = True,
) -> UbetterAccount:
    row = UbetterAccount(
        key=key.strip(),
        username=username.strip(),
        tenant_username=tenant_username.strip(),
        password_enc=encrypt_secret(password),
        base_url=(base_url or "").strip() or None,
        enabled=bool(enabled),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    await refresh_ubetter_account_snapshot(db)
    return row


async def update_ubetter_account(
    db: AsyncSession,
    row: UbetterAccount,
    *,
    key: Optional[str] = None,
    username: Optional[str] = None,
    tenant_username: Optional[str] = None,
    password: Optional[str] = None,
    base_url: Optional[str] = None,
    enabled: Optional[bool] = None,
    clear_base_url: bool = False,
) -> UbetterAccount:
    if key is not None:
        row.key = key.strip()
    if username is not None:
        row.username = username.strip()
    if tenant_username is not None:
        row.tenant_username = tenant_username.strip()
    if password is not None and str(password).strip():
        row.password_enc = encrypt_secret(str(password).strip())
    if clear_base_url:
        row.base_url = None
    elif base_url is not None:
        row.base_url = base_url.strip() or None
    if enabled is not None:
        row.enabled = bool(enabled)
    await db.commit()
    await db.refresh(row)
    await refresh_ubetter_account_snapshot(db)
    return row


async def delete_ubetter_account(db: AsyncSession, row: UbetterAccount) -> str:
    key = row.key
    await db.delete(row)
    await db.commit()
    await refresh_ubetter_account_snapshot(db)
    return key


async def delete_all_ubetter_accounts_for_tests(db: AsyncSession) -> None:
    await db.execute(delete(UbetterAccount))
    await db.commit()
    await refresh_ubetter_account_snapshot(db)
