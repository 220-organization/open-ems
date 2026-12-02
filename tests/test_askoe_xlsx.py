"""ASKOE workbook matches the DTEK hourly layout and MWh scale."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET
import zipfile
from datetime import date
from io import BytesIO

from app.askoe_xlsx import (
    CHANNEL_A_PLUS,
    HOUR_LABELS,
    build_askoe_example_xlsx,
    build_askoe_multi_sheet_xlsx,
    build_askoe_xlsx,
    kwh_to_mwh,
    parse_askoe_xlsx,
)

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _cells(blob: bytes) -> dict[str, str]:
    with zipfile.ZipFile(BytesIO(blob)) as archive:
        root = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    out: dict[str, str] = {}
    for cell in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c"):
        ref = cell.attrib.get("r")
        if not ref:
            continue
        value = cell.find("m:v", NS)
        if value is not None and value.text is not None:
            out[ref] = value.text
            continue
        text = cell.find("m:is/m:t", NS)
        if text is not None and text.text is not None:
            out[ref] = text.text
    return out


def _pack_two_sheets(a_plus_xml: str, other_xml: str) -> bytes:
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
    workbook = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets>
<sheet name="A+" sheetId="1" r:id="rId1"/>
<sheet name="R+" sheetId="2" r:id="rId2"/>
</sheets>
</workbook>"""
    workbook_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>
</Relationships>"""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/worksheets/sheet1.xml", a_plus_xml)
        archive.writestr("xl/worksheets/sheet2.xml", other_xml)
    return buf.getvalue()


class TestAskoeXlsx(unittest.TestCase):
    def test_kwh_to_mwh(self) -> None:
        self.assertEqual(kwh_to_mwh(3.2), 0.0032)
        self.assertIsNone(kwh_to_mwh(None))

    def test_day_sheet_matches_askoe_rows(self) -> None:
        hours = [None] * 24
        hours[0] = 3.2
        hours[1] = 0.0
        blob = build_askoe_xlsx(
            serial="67378533",
            days=[date(2025, 11, 1)],
            hourly_kwh=[hours],
            location='ПрАТ "ДТЕК"',
            point="ВРП (67378533)",
        )
        cells = _cells(blob)
        self.assertEqual(cells["A1"], "Розташування")
        self.assertEqual(cells["B2"], "ВРП (67378533)")
        self.assertEqual(cells["B3"], "A+ (Лічильник) Основн.")
        self.assertEqual(cells["B4"], "67378533")
        self.assertEqual(cells["A5"], "Час \\\\ дата")
        self.assertEqual(cells["B5"], "01.11.2025")
        self.assertEqual(cells["A6"], HOUR_LABELS[0])
        self.assertEqual(cells["A29"], "23:00-24:00")
        self.assertEqual(cells["B6"], "0.0032")
        self.assertEqual(cells["B7"], "0")
        self.assertNotIn("B8", cells)
        self.assertEqual(cells["A30"], "Разом")
        self.assertEqual(cells["B30"], "0.0032")
        self.assertEqual(cells["A31"], "Разом, загальне")
        self.assertEqual(cells["B31"], "0.0032")

    def test_parse_round_trip_converts_mwh_to_kwh(self) -> None:
        hours = [0.0] * 24
        hours[0] = 3.2
        hours[12] = 10.5
        blob = build_askoe_xlsx(
            serial="67378537",
            days=[date(2025, 9, 1), date(2025, 9, 2)],
            hourly_kwh=[hours, [1.0] * 24],
            location="DTEK",
            point='ВРП-3-2 (67378537)',
        )
        parsed = parse_askoe_xlsx(blob)
        self.assertEqual(parsed["serial"], "67378537")
        self.assertEqual(parsed["point"], 'ВРП-3-2 (67378537)')
        self.assertEqual(parsed["days"][0]["date"], "2025-09-01")
        self.assertEqual(parsed["days"][1]["date"], "2025-09-02")
        self.assertAlmostEqual(parsed["days"][0]["hourlyKwh"][0], 3.2)
        self.assertAlmostEqual(parsed["days"][0]["hourlyKwh"][12], 10.5)
        self.assertAlmostEqual(parsed["days"][1]["hourlyKwh"][0], 1.0)

    def test_parse_reads_only_a_plus_sheet(self) -> None:
        a_plus = build_askoe_xlsx(
            serial="111",
            days=[date(2025, 9, 1)],
            hourly_kwh=[[2.0] * 24],
            point="A+ meter",
        )
        with zipfile.ZipFile(BytesIO(a_plus)) as archive:
            a_xml = archive.read("xl/worksheets/sheet1.xml").decode()
        other = build_askoe_xlsx(
            serial="222",
            days=[date(2025, 9, 1)],
            hourly_kwh=[[9.0] * 24],
            point="R+ meter",
        )
        with zipfile.ZipFile(BytesIO(other)) as archive:
            other_xml = archive.read("xl/worksheets/sheet1.xml").decode()
        other_xml = other_xml.replace(CHANNEL_A_PLUS, "R+ (Лічильник) Основн.")
        blob = _pack_two_sheets(a_xml, other_xml)
        parsed = parse_askoe_xlsx(blob)
        self.assertEqual(parsed["serial"], "111")
        self.assertAlmostEqual(parsed["days"][0]["hourlyKwh"][0], 2.0)

    def test_parse_keeps_first_duplicate_date_column(self) -> None:
        """DTEK files may repeat the same calendar labels in later blocks."""
        first = [0.0] * 24
        first[14] = 1.68
        later = [0.0] * 24
        later[14] = 0.32
        blob = build_askoe_xlsx(
            serial="67378537",
            days=[date(2025, 9, 1), date(2025, 9, 1)],
            hourly_kwh=[first, later],
        )
        parsed = parse_askoe_xlsx(blob)
        self.assertEqual(len(parsed["days"]), 1)
        self.assertEqual(parsed["days"][0]["date"], "2025-09-01")
        self.assertAlmostEqual(parsed["days"][0]["hourlyKwh"][14], 1.68)

    def test_parse_merges_multiple_a_plus_tabs(self) -> None:
        blob = build_askoe_multi_sheet_xlsx(
            serial="67378537",
            location="DTEK",
            point="ВРП",
            sheets=[
                {
                    "name": "з 01.11.2025 по 30.11.2025",
                    "days": [date(2025, 11, 1)],
                    "hourly_kwh": [[1.0] * 24],
                },
                {
                    "name": "з 01.02.2026 по 28.02.2026",
                    "days": [date(2026, 2, 1)],
                    "hourly_kwh": [[2.0] * 24],
                },
                {
                    "name": "01.07.2026 по 31.07.2026",
                    "days": [date(2026, 7, 1)],
                    "hourly_kwh": [[3.0] * 24],
                },
            ],
        )
        with zipfile.ZipFile(BytesIO(blob)) as archive:
            names = [
                sheet.attrib.get("name")
                for sheet in ET.fromstring(archive.read("xl/workbook.xml")).findall(
                    "m:sheets/m:sheet", NS
                )
            ]
            self.assertEqual(
                names,
                [
                    "з 01.11.2025 по 30.11.2025",
                    "з 01.02.2026 по 28.02.2026",
                    "01.07.2026 по 31.07.2026",
                ],
            )
            self.assertIn("xl/worksheets/sheet3.xml", archive.namelist())
        parsed = parse_askoe_xlsx(blob)
        self.assertEqual(
            [day["date"] for day in parsed["days"]],
            ["2025-11-01", "2026-02-01", "2026-07-01"],
        )
        self.assertEqual(parsed["firstDate"], "2025-11-01")
        self.assertAlmostEqual(parsed["days"][0]["hourlyKwh"][0], 1.0)
        self.assertAlmostEqual(parsed["days"][2]["hourlyKwh"][0], 3.0)

    def test_first_date_follows_sheet_order_not_chronology(self) -> None:
        """Later calendar months can sit on the first workbook tab."""
        blob = build_askoe_multi_sheet_xlsx(
            serial="67378558",
            location="DTEK",
            point="ВРП",
            sheets=[
                {
                    "name": "з 01.11.2025 по 02.11.2025",
                    "days": [date(2025, 11, 1), date(2025, 11, 2)],
                    "hourly_kwh": [[1.0] * 24, [1.1] * 24],
                },
                {
                    "name": "з 01.09.2025 по 02.09.2025",
                    "days": [date(2025, 9, 1), date(2025, 9, 2)],
                    "hourly_kwh": [[2.0] * 24, [2.1] * 24],
                },
            ],
        )
        parsed = parse_askoe_xlsx(blob)
        self.assertEqual(parsed["firstDate"], "2025-11-01")
        self.assertEqual(
            [day["date"] for day in parsed["days"]],
            ["2025-09-01", "2025-09-02", "2025-11-01", "2025-11-02"],
        )

    def test_example_workbook_has_three_dtek_tabs(self) -> None:
        blob = build_askoe_example_xlsx()
        with zipfile.ZipFile(BytesIO(blob)) as archive:
            names = [
                sheet.attrib.get("name")
                for sheet in ET.fromstring(archive.read("xl/workbook.xml")).findall(
                    "m:sheets/m:sheet", NS
                )
            ]
        self.assertEqual(
            names,
            [
                "з 01.11.2025 по 30.11.2025",
                "з 01.02.2026 по 28.02.2026",
                "01.07.2026 по 31.07.2026",
            ],
        )
        parsed = parse_askoe_xlsx(blob)
        self.assertEqual(parsed["days"][0]["date"], "2025-11-01")
        self.assertEqual(parsed["firstDate"], "2025-11-01")
        self.assertEqual(parsed["serial"], "10000001")
        self.assertIn("***", parsed["location"])
        self.assertIn("***", parsed["point"])
        # Full Nov (30) + Feb (28) + Jul (31).
        self.assertEqual(len(parsed["days"]), 89)
        self.assertEqual(parsed["days"][-1]["date"], "2026-07-31")

    def test_parse_rejects_bad_file(self) -> None:
        with self.assertRaises(ValueError):
            parse_askoe_xlsx(b"not-an-xlsx")
