"""DTEK ASKOE hourly consumption workbook.

Layout matches the commercial export (hours down, days across, values in MWh):

    Розташування / Точка обліку / Канал обліку A+
    Серійний номер, then one column per calendar day
    00:00-01:00 … 23:00-24:00, Разом, Разом, загальне
"""

from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Any, Optional
from xml.sax.saxutils import escape

# ASKOE A+ cells are megawatt-hours. Open EMS stores kilowatt-hours.
KWH_PER_MWH = 1000.0

HOUR_LABELS = tuple(
    f"{hour:02d}:00-{hour + 1:02d}:00" if hour < 23 else "23:00-24:00" for hour in range(24)
)

CHANNEL_A_PLUS = "A+ (Лічильник) Основн."
_SS_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_HOUR_LABEL_TO_INDEX = {label: hour for hour, label in enumerate(HOUR_LABELS)}
_DATE_ROW_LABEL = "Час \\ дата"
_DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")


def kwh_to_mwh(kwh: Optional[float]) -> Optional[float]:
    if kwh is None:
        return None
    return float(kwh) / KWH_PER_MWH


def mwh_to_kwh(mwh: Optional[float]) -> Optional[float]:
    if mwh is None:
        return None
    return float(mwh) * KWH_PER_MWH


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        if not ("A" <= ch <= "Z"):
            break
        n = n * 26 + (ord(ch) - 64)
    return n


def _cell_ref_parts(ref: str) -> tuple[int, int]:
    match = re.match(r"^([A-Z]+)(\d+)$", (ref or "").upper())
    if not match:
        return 0, 0
    return _col_index(match.group(1)), int(match.group(2))


def _load_shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    out: list[str] = []
    for item in root.findall("m:si", _SS_NS):
        parts = [node.text or "" for node in item.findall(".//m:t", _SS_NS)]
        out.append("".join(parts))
    return out


def _sheet_paths(archive: zipfile.ZipFile) -> list[str]:
    names = archive.namelist()
    sheets = [name for name in names if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")]
    sheets.sort(key=lambda name: int(re.search(r"sheet(\d+)\.xml$", name).group(1)) if re.search(r"sheet(\d+)\.xml$", name) else 0)
    return sheets


def _cell_text(cell: ET.Element, shared: list[str]) -> Optional[str]:
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        parts = [node.text or "" for node in cell.findall("m:is//m:t", _SS_NS)]
        return "".join(parts)
    value = cell.find("m:v", _SS_NS)
    if value is None or value.text is None:
        return None
    if cell_type == "s":
        try:
            return shared[int(value.text)]
        except (ValueError, IndexError):
            return None
    return value.text


def _parse_number(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_day(raw: Optional[str]) -> Optional[date]:
    if raw is None:
        return None
    text = str(raw).strip()
    match = _DATE_RE.match(text)
    if match:
        day, month, year = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        try:
            return date(year, month, day)
        except ValueError:
            return None
    # Excel serial date stored as a number.
    number = _parse_number(text)
    if number is None or number < 20000:
        return None
    try:
        return (datetime(1899, 12, 30) + timedelta(days=float(number))).date()
    except (OverflowError, ValueError):
        return None


def _sheet_grid(archive: zipfile.ZipFile, sheet_path: str, shared: list[str]) -> dict[tuple[int, int], str]:
    root = ET.fromstring(archive.read(sheet_path))
    grid: dict[tuple[int, int], str] = {}
    for cell in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c"):
        ref = cell.attrib.get("r")
        if not ref:
            continue
        col, row = _cell_ref_parts(ref)
        if col <= 0 or row <= 0:
            continue
        text = _cell_text(cell, shared)
        if text is None:
            continue
        grid[(col, row)] = text
    return grid


def _grid_value(grid: dict[tuple[int, int], str], col: int, row: int) -> Optional[str]:
    return grid.get((col, row))


def _parse_a_plus_sheet(grid: dict[tuple[int, int], str]) -> Optional[dict[str, Any]]:
    """Parse one worksheet grid. None when this sheet is not the A+ channel."""
    channel = (_grid_value(grid, 2, 3) or "").strip()
    if "A+" not in channel:
        return None

    date_row = None
    for (col, row), value in grid.items():
        if col == 1 and value.strip() in {_DATE_ROW_LABEL, "Час \\\\ дата"}:
            date_row = row
            break
    if date_row is None:
        raise ValueError("ASKOE date row (Час \\ дата) not found")

    day_cols: list[tuple[int, date]] = []
    for (col, row), value in sorted(grid.items()):
        if row != date_row or col < 2:
            continue
        day = _parse_day(value)
        if day is not None:
            day_cols.append((col, day))
    if not day_cols:
        raise ValueError("ASKOE workbook has no day columns")

    hour_rows: dict[int, int] = {}
    for (col, row), value in grid.items():
        if col != 1:
            continue
        hour = _HOUR_LABEL_TO_INDEX.get(value.strip())
        if hour is not None:
            hour_rows[hour] = row
    if len(hour_rows) < 24:
        raise ValueError("ASKOE workbook is missing hourly rows 00:00–24:00")

    # DTEK exports sometimes repeat the same calendar labels in later column
    # blocks. Keep the first column for each date so the emulator opens the
    # earliest block in the sheet (the plan's "first date in the file").
    days_out: list[dict[str, Any]] = []
    seen_dates: set[str] = set()
    for col, day in day_cols:
        iso = day.isoformat()
        if iso in seen_dates:
            continue
        seen_dates.add(iso)
        hours: list[Optional[float]] = []
        for hour in range(24):
            raw = _grid_value(grid, col, hour_rows[hour])
            mwh = _parse_number(raw)
            hours.append(None if mwh is None else mwh_to_kwh(mwh))
        days_out.append({"date": iso, "hourlyKwh": hours})

    location = (_grid_value(grid, 2, 1) or "").strip()
    point = (_grid_value(grid, 2, 2) or "").strip()
    serial = (_grid_value(grid, 2, 4) or "").strip()
    return {
        "location": location,
        "point": point,
        "serial": serial,
        "days": days_out,
    }


def parse_askoe_xlsx(blob: bytes) -> dict[str, Any]:
    """Read a DTEK ASKOE workbook. Merges every A+ sheet (first date wins)."""
    if not blob:
        raise ValueError("Empty ASKOE file")
    try:
        archive = zipfile.ZipFile(BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise ValueError("File is not a valid .xlsx workbook") from exc
    with archive:
        shared = _load_shared_strings(archive)
        sheets = _sheet_paths(archive)
        if not sheets:
            raise ValueError("ASKOE workbook has no worksheets")
        last_error: Optional[Exception] = None
        meta: Optional[dict[str, str]] = None
        days_out: list[dict[str, Any]] = []
        seen_dates: set[str] = set()
        # First calendar day as it appears in the workbook (sheet order × columns),
        # before chronological sort — emulator should open on this date.
        first_date: Optional[str] = None
        for path in sheets:
            grid = _sheet_grid(archive, path, shared)
            try:
                parsed = _parse_a_plus_sheet(grid)
            except ValueError as exc:
                last_error = exc
                continue
            if parsed is None:
                continue
            if meta is None:
                meta = {
                    "location": parsed["location"],
                    "point": parsed["point"],
                    "serial": parsed["serial"],
                }
            for day in parsed["days"]:
                iso = str(day.get("date") or "")
                if not iso or iso in seen_dates:
                    continue
                seen_dates.add(iso)
                if first_date is None:
                    first_date = iso
                days_out.append(day)
        if meta is not None and days_out:
            days_out.sort(key=lambda item: str(item.get("date") or ""))
            return {
                **meta,
                "days": days_out,
                "firstDate": first_date or str(days_out[0].get("date") or ""),
            }
        if last_error is not None:
            raise last_error
        raise ValueError("ASKOE workbook has no A+ (Лічильник) sheet")


def _col_letter(index: int) -> str:
    """1-based column index to Excel letters."""
    n = int(index)
    letters = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _cell_ref(col: int, row: int) -> str:
    return f"{_col_letter(col)}{row}"


def _text_cell(col: int, row: int, value: str) -> str:
    return (
        f'<c r="{_cell_ref(col, row)}" t="inlineStr"><is><t xml:space="preserve">'
        f"{escape(value)}</t></is></c>"
    )


def _number_cell(col: int, row: int, value: float) -> str:
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    if text in {"", "-", "-0"}:
        text = "0"
    return f'<c r="{_cell_ref(col, row)}"><v>{text}</v></c>'


def _sheet_tab_name(days: list[date], *, with_prefix: bool = True) -> str:
    """Excel tab title like DTEK: ``з 01.11.2025 по 30.11.2025`` (max 31 chars)."""
    if not days:
        return "ASKOE"
    start = days[0].strftime("%d.%m.%Y")
    end = days[-1].strftime("%d.%m.%Y")
    name = f"з {start} по {end}" if with_prefix else f"{start} по {end}"
    return name[:31]


def _build_a_plus_sheet_xml(
    *,
    serial: str,
    days: list[date],
    hourly_kwh: list[list[Optional[float]]],
    location: str,
    point: str,
) -> str:
    """Worksheet XML for one A+ channel block (hours down, days across, MWh)."""
    if len(hourly_kwh) != len(days):
        raise ValueError("hourly_kwh must have one row of hours per day")
    point_label = point or serial
    rows: list[str] = []

    def add_row(row_index: int, cells: list[str]) -> None:
        rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    add_row(1, [_text_cell(1, 1, "Розташування"), _text_cell(2, 1, location)])
    add_row(2, [_text_cell(1, 2, "Точка обліку"), _text_cell(2, 2, point_label)])
    add_row(3, [_text_cell(1, 3, "Канал обліку"), _text_cell(2, 3, CHANNEL_A_PLUS)])

    serial_cells = [_text_cell(1, 4, "Серійний номер")]
    date_cells = [_text_cell(1, 5, "Час \\\\ дата")]
    for index, day in enumerate(days):
        col = index + 2
        serial_cells.append(_text_cell(col, 4, serial))
        date_cells.append(_text_cell(col, 5, day.strftime("%d.%m.%Y")))
    add_row(4, serial_cells)
    add_row(5, date_cells)

    daily_totals: list[Optional[float]] = []
    for hours in hourly_kwh:
        total = 0.0
        seen = False
        for value in hours[:24]:
            mwh = kwh_to_mwh(value)
            if mwh is None:
                continue
            total += mwh
            seen = True
        daily_totals.append(total if seen else None)

    for hour, label in enumerate(HOUR_LABELS):
        row_index = 6 + hour
        cells = [_text_cell(1, row_index, label)]
        for index, hours in enumerate(hourly_kwh):
            mwh = kwh_to_mwh(hours[hour] if hour < len(hours) else None)
            if mwh is None:
                continue
            cells.append(_number_cell(index + 2, row_index, mwh))
        add_row(row_index, cells)

    total_cells = [_text_cell(1, 30, "Разом")]
    for index, total in enumerate(daily_totals):
        if total is None:
            continue
        total_cells.append(_number_cell(index + 2, 30, total))
    add_row(30, total_cells)

    grand = sum(value for value in daily_totals if value is not None)
    grand_cells = [_text_cell(1, 31, "Разом, загальне")]
    if any(value is not None for value in daily_totals):
        grand_cells.append(_number_cell(2, 31, grand))
    add_row(31, grand_cells)

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(rows)}</sheetData></worksheet>"
    )


def build_askoe_xlsx(
    *,
    serial: str,
    days: list[date],
    hourly_kwh: list[list[Optional[float]]],
    location: str = "Deye",
    point: str = "",
    sheet_name: Optional[str] = None,
) -> bytes:
    """One A+ sheet. ``hourly_kwh[day_index]`` is 24 Kyiv hours of consumption, kWh."""
    sheet = _build_a_plus_sheet_xml(
        serial=serial,
        days=days,
        hourly_kwh=hourly_kwh,
        location=location,
        point=point,
    )
    name = (sheet_name or _sheet_tab_name(days))[:31] or "ASKOE"
    return _pack_xlsx([(name, sheet)])


def build_askoe_multi_sheet_xlsx(
    *,
    serial: str,
    sheets: list[dict[str, Any]],
    location: str = "Deye",
    point: str = "",
) -> bytes:
    """Several A+ tabs, named like DTEK (``з DD.MM.YYYY по DD.MM.YYYY``).

    Each ``sheets`` item: ``{name?, days, hourly_kwh, with_prefix?}``.
    """
    if not sheets:
        raise ValueError("At least one sheet is required")
    packed: list[tuple[str, str]] = []
    used_names: set[str] = set()
    for index, item in enumerate(sheets):
        days = list(item["days"])
        hourly = list(item["hourly_kwh"])
        with_prefix = bool(item.get("with_prefix", True))
        raw_name = str(item.get("name") or "").strip() or _sheet_tab_name(
            days, with_prefix=with_prefix
        )
        name = raw_name[:31] or f"ASKOE{index + 1}"
        # Excel sheet names must be unique.
        base = name
        suffix = 2
        while name in used_names:
            trim = 31 - len(str(suffix)) - 1
            name = f"{base[:trim]}_{suffix}"
            suffix += 1
        used_names.add(name)
        packed.append(
            (
                name,
                _build_a_plus_sheet_xml(
                    serial=serial,
                    days=days,
                    hourly_kwh=hourly,
                    location=location,
                    point=point,
                ),
            )
        )
    return _pack_xlsx(packed)


def _demo_day_hours(day_index: int) -> list[float]:
    """Mild morning + evening peak load in kWh for sample workbooks."""
    hours: list[float] = []
    for hour in range(24):
        base = 2.0 + day_index * 0.5
        if 7 <= hour <= 10:
            base += 3.0
        if 17 <= hour <= 21:
            base += 5.0
        hours.append(base)
    return hours


def _month_end(day: date) -> date:
    """Last calendar day of ``day``'s month (non-leap Feb → 28)."""
    if day.month == 2:
        return date(day.year, 2, 28)
    if day.month in {4, 6, 9, 11}:
        return date(day.year, day.month, 30)
    return date(day.year, day.month, 31)


def build_askoe_example_xlsx() -> bytes:
    """Three DTEK-style month tabs with every day of each month filled."""
    # Obfuscated placeholders — no real counterparty / site names.
    location = 'ТОВ "***"/ТП/ТП-0001/2 СШ 0,4 кВ'
    point = 'ВРП-1 (***) (10000001)'
    serial = "10000001"

    def month_block(start: date, *, with_prefix: bool = True) -> dict[str, Any]:
        month_end = _month_end(start)
        day_count = (month_end - start).days + 1
        days = [start + timedelta(days=offset) for offset in range(day_count)]
        return {
            "name": _sheet_tab_name([start, month_end], with_prefix=with_prefix),
            "days": days,
            "hourly_kwh": [
                _demo_day_hours(offset + start.toordinal() % 5) for offset in range(day_count)
            ],
            "with_prefix": with_prefix,
        }

    return build_askoe_multi_sheet_xlsx(
        serial=serial,
        location=location,
        point=point,
        sheets=[
            month_block(date(2025, 11, 1), with_prefix=True),
            month_block(date(2026, 2, 1), with_prefix=True),
            # Real DTEK often drops the leading «з» on the last tab.
            month_block(date(2026, 7, 1), with_prefix=False),
        ],
    )


def _pack_xlsx(sheets: list[tuple[str, str]]) -> bytes:
    """Pack one or more worksheet XML payloads into an .xlsx zip."""
    if not sheets:
        raise ValueError("No worksheets to pack")
    override_parts = [
        f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for index in range(1, len(sheets) + 1)
    ]
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        f"{''.join(override_parts)}"
        "</Types>"
    )
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
    sheet_elems = []
    workbook_rel_elems = []
    for index, (sheet_name, _xml) in enumerate(sheets, start=1):
        sheet_elems.append(
            f'<sheet name="{escape(sheet_name)}" sheetId="{index}" r:id="rId{index}"/>'
        )
        workbook_rel_elems.append(
            f'<Relationship Id="rId{index}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{index}.xml"/>'
        )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{''.join(sheet_elems)}</sheets></workbook>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{''.join(workbook_rel_elems)}"
        "</Relationships>"
    )
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for index, (_name, sheet_xml) in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", sheet_xml)
    return buf.getvalue()
