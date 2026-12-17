"""Public /about ROI request: message format and honeypot."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from app.telegram_notify import format_about_roi_request_message


async def _fake_db():
    yield MagicMock()


class TestAboutRoiRequestMessage(unittest.TestCase):
    def test_message_contains_fields_and_tag(self) -> None:
        msg = format_about_roi_request_message(
            name="Іван",
            phone="+380981234567",
            company="ТОВ Тест",
            comment="АСКОЕ за пів року",
            page_url="https://220-km.com:9220/about",
        )
        self.assertIn("розрахунок ROI", msg)
        self.assertIn("Іван", msg)
        self.assertIn("+380981234567", msg)
        self.assertIn("ТОВ Тест", msg)
        self.assertIn("АСКОЕ за пів року", msg)
        self.assertIn("#РозрахунокROI", msg)
        self.assertIn("https://220-km.com:9220/about", msg)
        self.assertNotIn("<script>", msg)

    def test_questionnaire_message_lists_answers(self) -> None:
        msg = format_about_roi_request_message(
            name="Олена",
            phone="+380983333333",
            company="ТОВ Сонце",
            source="about_questionnaire",
            questionnaire={
                "role": {"label": "Посада", "value": "Головний енергетик"},
                "sesStatus": {"label": "СЕС", "value": "Так, вже працює"},
            },
            page_url="https://220-km.com:9220/about/questionnaire",
        )
        self.assertIn("Анкета впровадження 220 EMS", msg)
        self.assertIn("Головний енергетик", msg)
        self.assertIn("Так, вже працює", msg)
        self.assertIn("#АнкетаEMS", msg)


class TestAboutRoiRequestEndpoint(unittest.TestCase):
    def setUp(self) -> None:
        app.dependency_overrides[get_db] = _fake_db

    def tearDown(self) -> None:
        app.dependency_overrides.pop(get_db, None)

    def test_honeypot_skips_side_effects(self) -> None:
        with (
            patch(
                "app.routers.sales_buy_request.send_telegram_message",
                new_callable=AsyncMock,
            ) as send_tg,
            patch(
                "app.routers.sales_buy_request.save_sales_buy_request",
                new_callable=AsyncMock,
            ) as save_row,
        ):
            client = TestClient(app)
            response = client.post(
                "/api/sales-buy-request",
                json={
                    "name": "Bot",
                    "phone": "+380981111111",
                    "company": "Spam",
                    "comment": "hi",
                    "website": "http://spam.example",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        send_tg.assert_not_called()
        save_row.assert_not_called()

    def test_valid_request_notifies_and_stores(self) -> None:
        with (
            patch(
                "app.routers.sales_buy_request.send_telegram_message",
                new_callable=AsyncMock,
                return_value=True,
            ) as send_tg,
            patch(
                "app.routers.sales_buy_request.save_sales_buy_request",
                new_callable=AsyncMock,
                return_value=object(),
            ) as save_row,
        ):
            client = TestClient(app)
            response = client.post(
                "/api/sales-buy-request",
                json={
                    "name": "Марія",
                    "phone": "+380982222222",
                    "company": "Завод",
                    "comment": "Хочу КП",
                    "page_url": "https://220-km.com:9220/about",
                    "website": "",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        send_tg.assert_awaited_once()
        save_row.assert_awaited_once()
        kwargs = save_row.await_args.kwargs
        self.assertEqual(kwargs["kind"], "bess")
        self.assertEqual(kwargs["name"], "Марія")
        self.assertEqual(kwargs["payload"]["source"], "about")
        self.assertEqual(kwargs["payload"]["company"], "Завод")


if __name__ == "__main__":
    unittest.main()
