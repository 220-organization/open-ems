"""Paid RDN consultation — Monobank checkout + status poll + support Telegram notify."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin_auth import require_admin_token
from app.db import get_db
from app.rdn_consultation_payment import (
    MAX_AMOUNT_UAH,
    MIN_AMOUNT_UAH,
    create_consultation_invoice,
    fetch_invoice_status,
    is_test_payment_enabled,
    is_valid_amount_uah,
    with_query,
)
from app.rdn_consultation_slots import list_consultation_days, require_available_slot, slot_label_uk
from app.rdn_consultation_store import (
    create_consultation_admin,
    delete_consultation_admin,
    list_consultations,
    list_paid_slot_ids,
    save_consultation,
    update_consultation_admin,
    update_consultation_status,
)
from app.tov_invoice_xlsx import build_tov_invoice_xlsx, buyer_from_requisites
from app.telegram_notify import (
    format_rdn_consultation_callback_message,
    format_rdn_consultation_paid_message,
    send_telegram_message,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/rdn-consultation", tags=["rdn-consultation"])

SUCCESS_STATUSES = frozenset({"SUCCESS"})
# In-memory map: our payment_id → invoice metadata (survives until process restart).
_PENDING: dict[str, dict] = {}


class PayCreateRequest(BaseModel):
    amount_uah: int = Field(
        ...,
        description=f"Consultation amount in UAH ({MIN_AMOUNT_UAH}–{MAX_AMOUNT_UAH})",
    )
    redirect_url: str = Field(..., min_length=8, max_length=2000)
    name: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=40)
    slot_id: Optional[str] = Field(None, max_length=32)
    description: str = Field(..., min_length=1, max_length=2000)


class PayCreateResponse(BaseModel):
    payment_id: str
    invoice_id: str
    page_url: str
    amount_uah: int


class PayStatusResponse(BaseModel):
    payment_id: str
    invoice_id: str
    status: str
    amount_uah: int
    name: Optional[str] = None
    phone: Optional[str] = None
    slot_id: Optional[str] = None
    slot_label: Optional[str] = None
    description: Optional[str] = None


class TovInvoiceRequest(BaseModel):
    amount_uah: int = Field(
        ...,
        description=f"Invoice amount in UAH ({MIN_AMOUNT_UAH}–{MAX_AMOUNT_UAH})",
    )
    requisites: str = Field(..., min_length=8, max_length=2000)


class PayTestRequest(BaseModel):
    amount_uah: int = Field(
        ...,
        description=f"Consultation amount in UAH ({MIN_AMOUNT_UAH}–{MAX_AMOUNT_UAH})",
    )
    name: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=40)
    slot_id: Optional[str] = Field(None, max_length=32)
    description: str = Field(..., min_length=1, max_length=2000)


def _public_webhook_url(request: Request) -> Optional[str]:
    host = (request.headers.get("x-forwarded-host") or request.url.hostname or "").split(",")[0].strip()
    if not host or host in {"localhost", "127.0.0.1"}:
        return None
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    return f"{proto}://{host}/api/rdn-consultation/webhook"


def _require_description(raw: Optional[str]) -> str:
    text = (raw or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="description is required")
    if len(text) > 2000:
        raise HTTPException(status_code=400, detail="description is too long")
    return text


async def _require_slot(db: AsyncSession, slot_id: Optional[str]) -> tuple[str, str]:
    raw = (slot_id or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Choose a consultation date and time")
    try:
        occupied = await list_paid_slot_ids(db)
        window = require_available_slot(raw, occupied_ids=occupied)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    sid = str(window["id"])
    return sid, slot_label_uk(sid)


def _status_response(payment_id: str, row: dict) -> PayStatusResponse:
    return PayStatusResponse(
        payment_id=payment_id,
        invoice_id=row["invoice_id"],
        status=str(row.get("status") or "created"),
        amount_uah=int(row["amount_uah"]),
        name=row.get("name"),
        phone=row.get("phone"),
        slot_id=row.get("slot_id"),
        slot_label=row.get("slot_label"),
        description=row.get("description"),
    )


async def _store_consultation(db: AsyncSession, **fields: Any) -> None:
    await save_consultation(db, **fields)


async def _store_status(db: AsyncSession, row: dict, *, payment_id: str = "") -> None:
    await update_consultation_status(
        db,
        status=str(row.get("status") or "created"),
        payment_id=payment_id or None,
        invoice_id=row.get("invoice_id"),
        name=row.get("name"),
        phone=row.get("phone"),
        slot_id=row.get("slot_id"),
        slot_label=row.get("slot_label"),
        description=row.get("description"),
    )


async def _notify_rdn_paid(row: dict) -> None:
    if str(row.get("status") or "").upper() not in SUCCESS_STATUSES:
        return
    if row.get("tg_notified") or row.get("tg_notify_started"):
        return
    row["tg_notify_started"] = True
    msg = format_rdn_consultation_paid_message(
        name=row.get("name") or "",
        phone=row.get("phone") or "",
        amount_uah=int(row.get("amount_uah") or 0),
        slot_label=row.get("slot_label"),
        description=row.get("description"),
    )
    ok = await send_telegram_message(msg)
    if ok:
        row["tg_notified"] = True
        logger.info("RDN consultation payment notified invoice=%s", row.get("invoice_id"))
    else:
        row["tg_notify_started"] = False
        logger.warning("RDN consultation TG notify failed invoice=%s", row.get("invoice_id"))


@router.post("/tov-invoice")
async def create_tov_invoice(payload: TovInvoiceRequest) -> Response:
    if not is_valid_amount_uah(payload.amount_uah):
        raise HTTPException(
            status_code=400,
            detail=f"amount_uah must be between {MIN_AMOUNT_UAH} and {MAX_AMOUNT_UAH}",
        )
    try:
        buyer, edrpou = buyer_from_requisites(payload.requisites)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Paste the buyer name and requisites") from exc
    content = build_tov_invoice_xlsx(buyer, amount_uah=payload.amount_uah)
    filename = f"rahunok-tov-{edrpou}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class AdminConsultationItem(BaseModel):
    id: str
    kind: str
    name: Optional[str] = None
    phone: Optional[str] = None
    slot_label: Optional[str] = None
    description: Optional[str] = None
    amount_uah: Optional[int] = None
    status: str
    created_on: datetime


class AdminConsultationListResponse(BaseModel):
    items: list[AdminConsultationItem]


class AdminConsultationWrite(BaseModel):
    kind: str = Field(..., min_length=1, max_length=16)
    name: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=40)
    slot_label: Optional[str] = Field(None, max_length=80)
    description: Optional[str] = Field(None, max_length=2000)
    amount_uah: Optional[int] = Field(None, ge=0, le=100_000)
    status: str = Field(..., min_length=1, max_length=32)


_ADMIN_KINDS = frozenset({"payment", "callback"})


def _require_admin_kind(kind: str) -> str:
    value = (kind or "").strip()
    if value not in _ADMIN_KINDS:
        raise HTTPException(status_code=400, detail="kind must be payment or callback")
    return value


@router.get("/admin", response_model=AdminConsultationListResponse)
async def list_admin_consultations(
    db: AsyncSession = Depends(get_db),
    _auth: str = Depends(require_admin_token),
) -> AdminConsultationListResponse:
    """Consultation requests. Local runs skip the password."""
    items = await list_consultations(db)
    return AdminConsultationListResponse(items=[AdminConsultationItem(**row) for row in items])


@router.post("/admin", response_model=AdminConsultationItem, status_code=201)
async def create_admin_consultation(
    payload: AdminConsultationWrite,
    db: AsyncSession = Depends(get_db),
    _auth: str = Depends(require_admin_token),
) -> AdminConsultationItem:
    kind = _require_admin_kind(payload.kind)
    row = await create_consultation_admin(
        db,
        kind=kind,
        status=payload.status.strip(),
        name=payload.name,
        phone=payload.phone,
        slot_label=payload.slot_label,
        description=payload.description,
        amount_uah=payload.amount_uah,
    )
    return AdminConsultationItem(**row)


@router.put("/admin/{row_id}", response_model=AdminConsultationItem)
async def update_admin_consultation(
    row_id: str,
    payload: AdminConsultationWrite,
    db: AsyncSession = Depends(get_db),
    _auth: str = Depends(require_admin_token),
) -> AdminConsultationItem:
    kind = _require_admin_kind(payload.kind)
    row = await update_consultation_admin(
        db,
        row_id,
        kind=kind,
        status=payload.status.strip(),
        name=payload.name,
        phone=payload.phone,
        slot_label=payload.slot_label,
        description=payload.description,
        amount_uah=payload.amount_uah,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Consultation not found")
    return AdminConsultationItem(**row)


@router.delete("/admin/{row_id}", status_code=204)
async def delete_admin_consultation(
    row_id: str,
    db: AsyncSession = Depends(get_db),
    _auth: str = Depends(require_admin_token),
) -> Response:
    deleted = await delete_consultation_admin(db, row_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Consultation not found")
    return Response(status_code=204)


@router.post("/pay", response_model=PayCreateResponse)
async def create_pay(
    payload: PayCreateRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> PayCreateResponse:
    if not is_valid_amount_uah(payload.amount_uah):
        raise HTTPException(
            status_code=400,
            detail=f"amount_uah must be between {MIN_AMOUNT_UAH} and {MAX_AMOUNT_UAH}",
        )
    slot_id, slot_label = await _require_slot(db, payload.slot_id)
    description = _require_description(payload.description)
    payment_id = str(uuid.uuid4())
    redirect_url = with_query(payload.redirect_url, rdnConsultPayment=payment_id)
    try:
        invoice = create_consultation_invoice(
            amount_uah=payload.amount_uah,
            redirect_url=redirect_url,
            reference=payment_id,
            webhook_url=_public_webhook_url(request),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        logger.exception("Failed to create RDN consultation invoice")
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    invoice_id = (invoice.get("invoiceId") or "").strip()
    page_url = (invoice.get("pageUrl") or "").strip()
    if not invoice_id or not page_url:
        raise HTTPException(status_code=502, detail="Invalid Monobank invoice response")

    _PENDING[payment_id] = {
        "invoice_id": invoice_id,
        "amount_uah": payload.amount_uah,
        "name": (payload.name or "").strip() or None,
        "phone": (payload.phone or "").strip() or None,
        "slot_id": slot_id,
        "slot_label": slot_label,
        "description": description,
        "status": "created",
    }
    await _store_consultation(
        db,
        kind="payment",
        status="created",
        name=_PENDING[payment_id]["name"],
        phone=_PENDING[payment_id]["phone"],
        slot_id=slot_id,
        slot_label=slot_label,
        description=description,
        amount_uah=payload.amount_uah,
        invoice_id=invoice_id,
        payment_id=payment_id,
    )
    return PayCreateResponse(
        payment_id=payment_id,
        invoice_id=invoice_id,
        page_url=page_url,
        amount_uah=payload.amount_uah,
    )


@router.get("/payments/{payment_id}", response_model=PayStatusResponse)
async def get_payment_status(
    payment_id: str,
    db: AsyncSession = Depends(get_db),
) -> PayStatusResponse:
    row = _PENDING.get(payment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    status = (row.get("status") or "created").upper()
    if status not in SUCCESS_STATUSES and status not in {"FAILURE", "EXPIRED", "REVERSED"}:
        remote = fetch_invoice_status(row["invoice_id"])
        if remote:
            status = remote
            row["status"] = status
    if status in SUCCESS_STATUSES:
        await _notify_rdn_paid(row)
    await _store_status(db, row, payment_id=payment_id)
    return _status_response(payment_id, row)


class InvoiceStatusRequest(BaseModel):
    invoice_id: str = Field(..., min_length=4, max_length=120)
    amount_uah: int = Field(
        ...,
        description=f"Consultation amount in UAH ({MIN_AMOUNT_UAH}–{MAX_AMOUNT_UAH})",
    )
    name: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=40)
    slot_id: Optional[str] = Field(None, max_length=32)
    description: Optional[str] = Field(None, max_length=2000)


@router.post("/invoice-status", response_model=PayStatusResponse)
async def post_invoice_status(
    payload: InvoiceStatusRequest,
    db: AsyncSession = Depends(get_db),
) -> PayStatusResponse:
    """Fallback when in-memory payment map was lost after redirect (multi-restart)."""
    if not is_valid_amount_uah(payload.amount_uah):
        raise HTTPException(
            status_code=400,
            detail=f"amount_uah must be between {MIN_AMOUNT_UAH} and {MAX_AMOUNT_UAH}",
        )
    invoice_id = payload.invoice_id.strip()
    remote = fetch_invoice_status(invoice_id)
    if not remote:
        raise HTTPException(status_code=502, detail="Unable to fetch invoice status")
    row = next((r for r in _PENDING.values() if r.get("invoice_id") == invoice_id), None)
    if row is None:
        slot_id = (payload.slot_id or "").strip() or None
        row = {
            "invoice_id": invoice_id,
            "amount_uah": payload.amount_uah,
            "name": (payload.name or "").strip() or None,
            "phone": (payload.phone or "").strip() or None,
            "slot_id": slot_id,
            "slot_label": slot_label_uk(slot_id) if slot_id else None,
            "description": (payload.description or "").strip() or None,
            "status": remote,
        }
        _PENDING[f"invoice:{invoice_id}"] = row
    else:
        row["status"] = remote
        if payload.name:
            row["name"] = payload.name.strip()
        if payload.phone:
            row["phone"] = payload.phone.strip()
        if payload.slot_id:
            sid = payload.slot_id.strip()
            row["slot_id"] = sid
            row["slot_label"] = slot_label_uk(sid)
        if payload.description and payload.description.strip():
            row["description"] = payload.description.strip()
    if remote in SUCCESS_STATUSES:
        await _notify_rdn_paid(row)
    await _store_status(db, row, payment_id="")
    return _status_response("", row)


@router.post("/webhook")
async def monobank_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Monobank invoice webhook — notify support as soon as payment succeeds."""
    try:
        body = await request.json()
    except Exception:
        return {"ok": True}
    if not isinstance(body, dict):
        return {"ok": True}
    invoice_id = str(body.get("invoiceId") or "").strip()
    status = str(body.get("status") or "").upper()
    if not invoice_id:
        return {"ok": True}
    row = next((r for r in _PENDING.values() if r.get("invoice_id") == invoice_id), None)
    if row is None:
        return {"ok": True}
    if status:
        row["status"] = status
    if status in SUCCESS_STATUSES:
        await _notify_rdn_paid(row)
    await _store_status(db, row, payment_id="")
    return {"ok": True}


@router.post("/pay-test", response_model=PayStatusResponse)
async def create_test_pay(
    payload: PayTestRequest,
    db: AsyncSession = Depends(get_db),
) -> PayStatusResponse:
    """Local/dev only: mark payment SUCCESS without Monobank."""
    if not is_test_payment_enabled():
        raise HTTPException(status_code=404, detail="Not found")
    if not is_valid_amount_uah(payload.amount_uah):
        raise HTTPException(
            status_code=400,
            detail=f"amount_uah must be between {MIN_AMOUNT_UAH} and {MAX_AMOUNT_UAH}",
        )
    slot_id, slot_label = await _require_slot(db, payload.slot_id)
    description = _require_description(payload.description)
    payment_id = str(uuid.uuid4())
    invoice_id = f"local-test-{payment_id}"
    _PENDING[payment_id] = {
        "invoice_id": invoice_id,
        "amount_uah": payload.amount_uah,
        "name": (payload.name or "").strip() or None,
        "phone": (payload.phone or "").strip() or None,
        "slot_id": slot_id,
        "slot_label": slot_label,
        "description": description,
        "status": "SUCCESS",
    }
    await _store_consultation(
        db,
        kind="payment",
        status="SUCCESS",
        name=_PENDING[payment_id]["name"],
        phone=_PENDING[payment_id]["phone"],
        slot_id=slot_id,
        slot_label=slot_label,
        description=description,
        amount_uah=payload.amount_uah,
        invoice_id=invoice_id,
        payment_id=payment_id,
    )
    await _notify_rdn_paid(_PENDING[payment_id])
    return _status_response(payment_id, _PENDING[payment_id])


class CallbackRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    phone: str = Field(..., min_length=5, max_length=40)
    slot_id: str = Field(..., min_length=8, max_length=32)


class CallbackResponse(BaseModel):
    ok: bool = True
    notified: bool = False


@router.get("/slots")
async def get_consultation_slots(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """From next Kyiv week × 3 windows/day; paid SUCCESS slots and ~20% others are busy."""
    occupied = await list_paid_slot_ids(db)
    days = list_consultation_days(occupied_ids=occupied)
    return {"ok": True, "days": days}


@router.post("/callback", response_model=CallbackResponse)
async def create_callback(
    payload: CallbackRequest,
    db: AsyncSession = Depends(get_db),
) -> CallbackResponse:
    """Notify support chat about a callback request. Does not open Telegram for the user."""
    name = payload.name.strip()
    phone = payload.phone.strip()
    if len(name) < 1 or len(phone) < 5:
        raise HTTPException(status_code=400, detail="name and phone are required")
    _slot_id, slot_label = await _require_slot(db, payload.slot_id)
    msg = format_rdn_consultation_callback_message(name=name, phone=phone, slot_label=slot_label)
    notified = await send_telegram_message(msg)
    if not notified:
        raise HTTPException(status_code=502, detail="Unable to notify support")
    await _store_consultation(
        db,
        kind="callback",
        status="requested",
        name=name,
        phone=phone,
        slot_id=_slot_id,
        slot_label=slot_label,
    )
    logger.info("RDN consultation callback notified name=%s slot=%s", name, _slot_id)
    return CallbackResponse(ok=True, notified=True)
