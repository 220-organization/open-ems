"""Telegram notifications for Open EMS (support 220 chat)."""

from __future__ import annotations

import html
import logging
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx

from app import settings

logger = logging.getLogger(__name__)

OPEN_EMS_SUPPORT_TAG = "#open_ems"


def tag_open_ems_support_message(text_msg: str) -> str:
    """Append the Open EMS hashtag once so support can filter every alert."""
    text = text_msg or ""
    if OPEN_EMS_SUPPORT_TAG in text:
        return text
    stripped = text.rstrip()
    if not stripped:
        return OPEN_EMS_SUPPORT_TAG
    return f"{stripped}\n\n{OPEN_EMS_SUPPORT_TAG}"


async def send_telegram_message(text_msg: str, *, chat_id: Optional[str] = None) -> bool:
    """
    Send HTML message to support chat.
    Returns True on success. Never raises — logs failures.
    """
    token = (settings.TELEGRAM_API_TOKEN or "").strip()
    target = (chat_id or settings.TELEGRAM_SUPPORT_CHAT_ID or "").strip()
    if not token or not target:
        logger.warning("Telegram notify skipped: token or chat_id missing")
        return False
    params = {
        "chat_id": target,
        "text": tag_open_ems_support_message(text_msg),
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }
    url = f"https://api.telegram.org/bot{token}/sendMessage?{urlencode(params)}"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(url)
            if resp.status_code >= 400:
                logger.error(
                    "Telegram send failed status=%s body=%s",
                    resp.status_code,
                    (resp.text or "")[:300],
                )
                return False
        return True
    except Exception:
        logger.exception("Telegram send failed")
        return False


def format_rdn_consultation_paid_message(
    *,
    name: str,
    phone: str,
    amount_uah: int,
    paid_at: Optional[datetime] = None,
    slot_label: Optional[str] = None,
    description: Optional[str] = None,
) -> str:
    """Ukrainian HTML alert for a paid RDN consultation."""
    kyiv = ZoneInfo("Europe/Kyiv")
    when = paid_at.astimezone(kyiv) if paid_at else datetime.now(tz=kyiv)
    time_str = when.strftime("%d.%m.%Y, %H:%M:%S")
    safe_name = html.escape((name or "").strip() or "—")
    safe_phone = html.escape((phone or "").strip() or "—")
    lines = [
        "<b>Оплатив консультацію по РДН.</b>",
        "",
        f"Ім'я: {safe_name}",
        f"Телефон: {safe_phone}",
    ]
    safe_description = html.escape((description or "").strip())
    if safe_description:
        lines.append(f"Опис: {safe_description}")
    lines.extend(
        [
            f"Сума: <b>{int(amount_uah)} грн</b>",
            f"Час оплати: {html.escape(time_str)}",
        ]
    )
    if (slot_label or "").strip():
        lines.append(f"Слот: {html.escape(slot_label.strip())}")
    lines.extend(["", "#ОплатаКонсультаціїПоРДН"])
    return "\n".join(lines)


def format_dam_xlsx_paid_message(
    *,
    amount_uah: int,
    paid_at: Optional[datetime] = None,
) -> str:
    """Ukrainian HTML alert for a paid DAM prices Excel download."""
    kyiv = ZoneInfo("Europe/Kyiv")
    when = paid_at.astimezone(kyiv) if paid_at else datetime.now(tz=kyiv)
    time_str = when.strftime("%d.%m.%Y, %H:%M:%S")
    return "\n".join(
        [
            "<b>Оплатив Excel з цінами РДН.</b>",
            "",
            f"Сума: <b>{int(amount_uah)} грн</b>",
            f"Час оплати: {html.escape(time_str)}",
            "",
            "#ОплатаЦінРДНExcel",
        ]
    )


def format_about_roi_request_message(
    *,
    name: str,
    phone: str,
    company: Optional[str] = None,
    comment: Optional[str] = None,
    page_url: Optional[str] = None,
    requested_at: Optional[datetime] = None,
    source: Optional[str] = None,
    questionnaire: Optional[dict] = None,
) -> str:
    """Ukrainian HTML alert for an /about ROI or EMS questionnaire request."""
    kyiv = ZoneInfo("Europe/Kyiv")
    when = requested_at.astimezone(kyiv) if requested_at else datetime.now(tz=kyiv)
    time_str = when.strftime("%d.%m.%Y, %H:%M:%S")
    is_q = (source or "").strip() == "about_questionnaire" or bool(questionnaire)
    lines = [
        (
            "<b>Анкета впровадження 220 EMS (сторінка /about/questionnaire).</b>"
            if is_q
            else "<b>Заявка на розрахунок ROI (сторінка /about).</b>"
        ),
        "",
        f"Ім'я: {html.escape((name or '').strip() or '—')}",
        f"Телефон: {html.escape((phone or '').strip() or '—')}",
    ]
    if (company or "").strip():
        lines.append(f"Компанія: {html.escape(company.strip())}")
    if isinstance(questionnaire, dict) and questionnaire:
        lines.append("")
        lines.append("<b>Відповіді анкети:</b>")
        for _key, row in list(questionnaire.items())[:40]:
            if not isinstance(row, dict):
                continue
            label = html.escape(str(row.get("label") or _key).strip() or "—")
            raw_val = row.get("value")
            if isinstance(raw_val, list):
                val = ", ".join(str(x) for x in raw_val if str(x).strip())
            else:
                val = str(raw_val or "").strip()
            if not val:
                continue
            if len(val) > 400:
                val = val[:397] + "…"
            lines.append(f"• {label}: {html.escape(val)}")
    elif (comment or "").strip():
        comment_text = comment.strip()
        if len(comment_text) > 3500:
            comment_text = comment_text[:3497] + "…"
        lines.append(f"Коментар: {html.escape(comment_text)}")
    lines.append(f"Час заявки: {html.escape(time_str)}")
    lines.extend(["", "#АнкетаEMS" if is_q else "#РозрахунокROI"])
    raw_url = (page_url or "").strip()
    if raw_url.startswith("http://") or raw_url.startswith("https://"):
        lines.append(raw_url)
    return "\n".join(lines)


def format_rdn_consultation_callback_message(
    *,
    name: str,
    phone: str,
    requested_at: Optional[datetime] = None,
    slot_label: Optional[str] = None,
) -> str:
    """Ukrainian HTML alert for an RDN consultation callback request."""
    kyiv = ZoneInfo("Europe/Kyiv")
    when = requested_at.astimezone(kyiv) if requested_at else datetime.now(tz=kyiv)
    time_str = when.strftime("%d.%m.%Y, %H:%M:%S")
    safe_name = html.escape((name or "").strip() or "—")
    safe_phone = html.escape((phone or "").strip() or "—")
    lines = [
        "<b>Замовив консультацію по РДН.</b>",
        "",
        f"Ім'я: {safe_name}",
        f"Телефон: {safe_phone}",
        f"Час заявки: {html.escape(time_str)}",
    ]
    if (slot_label or "").strip():
        lines.append(f"Слот: {html.escape(slot_label.strip())}")
    lines.extend(["", "#ЗамовитиКонсультаціюПоРДН"])
    return "\n".join(lines)


def format_charger_buy_request_message(
    *,
    catalog: str,
    phone: str,
    name: Optional[str] = None,
    title: Optional[str] = None,
    sku: Optional[str] = None,
    price: Optional[str] = None,
    page_url: Optional[str] = None,
    product_url: Optional[str] = None,
    requested_at: Optional[datetime] = None,
) -> str:
    """Ukrainian HTML alert for a charger buy request (callback wanted)."""
    catalog_labels = {
        "home": "Домашні зарядки",
        "commercial": "Комерційні DC зарядки",
    }
    kyiv = ZoneInfo("Europe/Kyiv")
    when = requested_at.astimezone(kyiv) if requested_at else datetime.now(tz=kyiv)

    lines = [
        "<b>Заявка на купівлю зарядки.</b>",
        "",
        f"Каталог: {html.escape(catalog_labels.get(catalog, catalog))}",
    ]
    if title:
        lines.append(f"Модель: <b>{html.escape(title)}</b>")
    if sku:
        lines.append(f"Артикул: <code>{html.escape(sku)}</code>")
    if price:
        lines.append(f"Ціна: {html.escape(price)}")
    lines.append(f"Телефон: {html.escape(phone)}")
    if name:
        lines.append(f"Ім'я: {html.escape(name)}")
    lines.append(f"Час заявки: {html.escape(when.strftime('%d.%m.%Y, %H:%M:%S'))}")

    # Keep URLs unescaped so Telegram auto-link keeps query params (&).
    lines.append("")
    lines.append("#buyRequest")
    for link in (page_url, product_url):
        if link and link not in lines:
            lines.append(link)
    return "\n".join(lines)


def format_bess_lead_message(
    *,
    kind: str,
    channel: Optional[str] = None,
    preset_id: Optional[str] = None,
    business_type: Optional[str] = None,
    units: Optional[int] = None,
    total_usd: Optional[float] = None,
    contact: Optional[str] = None,
    name: Optional[str] = None,
    phone: Optional[str] = None,
    kit: Optional[dict[str, Any]] = None,
    page_url: Optional[str] = None,
) -> str:
    """Build Ukrainian HTML alert for Order BESS contact / discount lead."""
    biz_labels = {
        "fop": "ФОП (без ПДВ)",
        "vat": "Платник ПДВ",
        "cash": "Для Вирій інсталяторів",
    }
    channel_labels = {
        "telegram": "Telegram",
        "whatsapp": "WhatsApp",
    }
    title = {
        "offer": "Хоче пропозицію Order BESS",
        "contact": "Хоче пропозицію Order BESS",
        "discount": "Хоче знижку Order BESS",
        "buy": "Заявка на купівлю Order BESS",
    }.get(kind, "Order BESS")
    hashtag = {
        "offer": "#OrderBessOffer",
        "contact": "#OrderBessOffer",
        "discount": "#OrderBessDiscount",
        "buy": "#buyRequest",
    }.get(kind, "#OrderBess")

    kw = kit.get("kw") if isinstance(kit, dict) else None
    kwh = kit.get("kwh") if isinstance(kit, dict) else None
    lines_count = None
    if isinstance(kit, dict) and isinstance(kit.get("lines"), list):
        lines_count = len(kit["lines"])

    lines = [
        f"<b>{html.escape(title)}</b>",
        "",
    ]
    if channel:
        lines.append(f"Канал: <b>{html.escape(channel_labels.get(channel, channel))}</b>")
    if name:
        lines.append(f"Імʼя: {html.escape(name)}")
    if phone:
        lines.append(f"Телефон: {html.escape(phone)}")
    if contact and not (name or phone):
        lines.append(f"Контакт клієнта: {html.escape(contact)}")
    if preset_id:
        lines.append(f"Пресет: <code>{html.escape(str(preset_id))}</code>")
    if business_type:
        lines.append(
            f"Тип ціни: {html.escape(biz_labels.get(business_type, business_type))}"
        )
    if kw is not None or kwh is not None:
        lines.append(f"Комплект: {html.escape(str(kw or '—'))} кВт + {html.escape(str(kwh or '—'))} кВт·год")
    if units is not None:
        lines.append(f"Кількість комплектів: <b>{int(units)}</b>")
        if total_usd is not None:
            order_total = float(total_usd) * int(units)
            lines.append(
                f"Сума ×{int(units)}: <b>${order_total:,.2f}</b>".replace(",", " ")
            )
    if total_usd is not None:
        lines.append(f"Сума за 1 комплект: <b>${float(total_usd):,.2f}</b>".replace(",", " "))
    if lines_count is not None:
        lines.append(f"Позицій у BOM: {lines_count}")

    link = build_order_bess_page_url(
        page_url=page_url,
        preset_id=preset_id,
        business_type=business_type,
        units=units,
        kit=kit,
    )
    # Keep URL unescaped so Telegram auto-link keeps query params (&).
    lines.extend(["", hashtag, link])
    return "\n".join(lines)


ORDER_BESS_PUBLIC_PATH = "https://ems.220-km.com/order-bess"


def build_order_bess_page_url(
    *,
    page_url: Optional[str] = None,
    preset_id: Optional[str] = None,
    business_type: Optional[str] = None,
    units: Optional[int] = None,
    kit: Optional[dict[str, Any]] = None,
) -> str:
    """Prefer client page_url (full deep link); otherwise build from lead fields."""
    raw = (page_url or "").strip()
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw

    q: dict[str, str] = {}
    if business_type:
        q["biz"] = str(business_type)
    if preset_id:
        q["preset"] = str(preset_id)
    if units is not None:
        q["units"] = str(int(units))
    if isinstance(kit, dict) and str(preset_id or "") == "custom":
        inv = kit.get("inv") or kit.get("inverter")
        bat = kit.get("bat") or kit.get("battery")
        kwh = kit.get("kwh")
        if inv:
            q["inv"] = str(inv)
        if bat:
            q["bat"] = str(bat)
        if kwh is not None:
            q["kwh"] = str(kwh)
    if not q:
        return ORDER_BESS_PUBLIC_PATH
    return f"{ORDER_BESS_PUBLIC_PATH}?{urlencode(q)}"

