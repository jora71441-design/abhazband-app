import json
import os
import pathlib
import sys
import unittest
from unittest import mock

TESTS_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
for p in (str(REPO_ROOT), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from test_api_foundation import (  # noqa: E402
    EXPECTED_CORS_HEADERS,
    HAS_REAL_AIOHTTP,
    _build_signed_init_data,
    aiohttp_test_utils,
    bot,
)


class _DummySession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class TestWeekendCabinetAndRegistrationApi(unittest.IsolatedAsyncioTestCase):
    TEST_TOKEN = "123456789:TEST_TOKEN_WEEKEND_PR2"
    RIDER = {"id": 555123456, "username": "sochi_rider", "first_name": "Дмитрий"}

    def _signed_headers(self, user=None):
        init_data = _build_signed_init_data(self.TEST_TOKEN, user or self.RIDER)
        return {"X-Telegram-Init-Data": init_data}

    def _assert_cors(self, headers):
        for k, v in EXPECTED_CORS_HEADERS.items():
            self.assertEqual(headers.get(k), v, f"CORS mismatch for {k}")

    async def _call_get_cabinet(self, headers):
        if HAS_REAL_AIOHTTP:
            app = bot.create_web_app(include_lifecycle=False)
            async with aiohttp_test_utils.TestClient(aiohttp_test_utils.TestServer(app)) as client:
                resp = await client.get("/api/cabinet", headers=headers)
                return resp.status, await resp.json(), resp.headers
        req = bot.web.Request(method="GET", path="/api/cabinet", headers=headers)
        resp = await bot.api_cors_middleware(req, bot.api_cabinet_get)
        return resp.status, json.loads(resp.text), resp.headers

    async def _call_post_register(self, headers, payload):
        if HAS_REAL_AIOHTTP:
            app = bot.create_web_app(include_lifecycle=False)
            async with aiohttp_test_utils.TestClient(aiohttp_test_utils.TestServer(app)) as client:
                resp = await client.post("/api/rides/register", headers=headers, json=payload)
                return resp.status, await resp.json(), resp.headers
        req = bot.web.Request(
            method="POST",
            path="/api/rides/register",
            headers=headers,
            body=json.dumps(payload),
        )
        resp = await bot.api_cors_middleware(req, bot.api_rides_register_post)
        return resp.status, json.loads(resp.text), resp.headers

    async def test_cabinet_rejects_missing_or_invalid_init_data(self):
        with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN):
            status, body, headers = await self._call_get_cabinet({})
            self.assertEqual(status, 401)
            self.assertFalse(body["ok"])
            self._assert_cors(headers)

            status2, body2, _ = await self._call_get_cabinet({"X-Telegram-Init-Data": "user=%7B%22id%22%3A1%7D&hash=deadbeef"})
            self.assertEqual(status2, 401)
            self.assertFalse(body2["ok"])

    async def test_cabinet_hides_base_location_when_slot_is_pending(self):
        pending_slot = {
            "id": 10,
            "telegram_id": self.RIDER["id"],
            "username": self.RIDER["username"],
            "slot_id": "weekend_ny_2027",
            "slot_type": "weekend",
            "slot_title": "Abhaz Band Weekend: New Year 2027",
            "status": "pending",
            "tariff_note": "Группа: Шоссе",
            "total_amount": 10000,
            "paid_amount": 0,
        }
        with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN), \
             mock.patch.object(bot, "ClientSession", _DummySession), \
             mock.patch.object(bot, "sb_get_subscriber", mock.AsyncMock(return_value={"user_id": self.RIDER["id"], "first_name": "Дмитрий", "bonus_balance": 1000})), \
             mock.patch.object(bot, "supabase_list_user_slots_all", mock.AsyncMock(return_value=[pending_slot])), \
             mock.patch.dict(os.environ, {"BASE_LOCATION_TEXT": "SECRET_GAGRA_ADDRESS", "BASE_LOCATION_URL": "https://maps.example/secret"}, clear=False):
            status, body, headers = await self._call_get_cabinet(self._signed_headers())

        self.assertEqual(status, 200)
        self._assert_cors(headers)
        self.assertTrue(body["ok"])
        self.assertNotIn("base_location", body)
        self.assertEqual(body["weekend_ny_2027"]["status"], "pending")
        self.assertEqual(body["weekend_ny_2027"]["group"], "shosse")
        self.assertNotIn("base_location", body["weekend_ny_2027"])
        self.assertNotIn("SECRET_GAGRA_ADDRESS", json.dumps(body))

    async def test_cabinet_reveals_base_location_only_when_slot_is_confirmed_or_active(self):
        for confirmed_status in ("confirmed", "active"):
            with self.subTest(status=confirmed_status):
                slot = {
                    "id": 11,
                    "telegram_id": self.RIDER["id"],
                    "username": self.RIDER["username"],
                    "slot_id": "weekend_ny_2027",
                    "slot_type": "weekend",
                    "slot_title": "Abhaz Band Weekend: New Year 2027",
                    "status": confirmed_status,
                    "tariff_note": "Группа: Гравел",
                    "total_amount": 10000,
                    "paid_amount": 10000,
                }
                with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN), \
                     mock.patch.object(bot, "ClientSession", _DummySession), \
                     mock.patch.object(bot, "sb_get_subscriber", mock.AsyncMock(return_value={"user_id": self.RIDER["id"], "first_name": "Дмитрий"})), \
                     mock.patch.object(bot, "supabase_list_user_slots_all", mock.AsyncMock(return_value=[slot])), \
                     mock.patch.dict(os.environ, {"BASE_LOCATION_TEXT": "Гагра, ул. Нартаа 42", "BASE_LOCATION_URL": "https://yandex.ru/maps/?ll=40.2654,43.2785"}, clear=False):
                    status, body, headers = await self._call_get_cabinet(self._signed_headers())

                self.assertEqual(status, 200)
                self._assert_cors(headers)
                self.assertEqual(body["base_location"]["text"], "Гагра, ул. Нартаа 42")
                self.assertEqual(body["base_location"]["url"], "https://yandex.ru/maps/?ll=40.2654,43.2785")
                self.assertEqual(body["weekend_ny_2027"]["status"], confirmed_status)
                self.assertEqual(body["weekend_ny_2027"]["group"], "gravel")
                self.assertEqual(body["weekend_ny_2027"]["base_location"]["text"], "Гагра, ул. Нартаа 42")

    async def test_register_rejects_unauthorized_and_invalid_payload(self):
        with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN):
            status_unauth, body_unauth, _ = await self._call_post_register({}, {"ride_id": "weekend_ny_2027", "group": "shosse"})
            self.assertEqual(status_unauth, 401)
            self.assertFalse(body_unauth["ok"])

            status_bad_group, body_bad_group, _ = await self._call_post_register(
                self._signed_headers(),
                {"ride_id": "weekend_ny_2027", "group": "mtb_invalid"},
            )
            self.assertEqual(status_bad_group, 400)
            self.assertFalse(body_bad_group["ok"])

            status_no_id, _, _ = await self._call_post_register(
                self._signed_headers(),
                {"ride_id": "", "group": "shosse"},
            )
            self.assertEqual(status_no_id, 400)

    async def test_register_creates_pending_slot_notifies_admin_and_prevents_duplicates(self):
        # In-memory store simulating user_slots keyed by (telegram_id, slot_id)
        db_slots = {}

        async def fake_get_slot(_session, tid, sid):
            return db_slots.get((int(tid), str(sid)))

        async def fake_upsert_slot(session, telegram_id, username, slot_id, slot_type, slot_title, status="confirmed", tariff_note=None, total_amount=None):
            db_slots[(int(telegram_id), str(slot_id))] = {
                "id": 1,
                "telegram_id": int(telegram_id),
                "username": username,
                "slot_id": slot_id,
                "slot_type": slot_type,
                "slot_title": slot_title,
                "status": status,
                "tariff_note": tariff_note or "",
                "total_amount": int(total_amount or 0),
                "paid_amount": 0,
            }
            return True, "OK"

        send_msg_mock = mock.AsyncMock(return_value={"ok": True})

        with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN), \
             mock.patch.object(bot, "ADMIN_ID", 303365656), \
             mock.patch.object(bot, "ClientSession", _DummySession), \
             mock.patch.object(bot, "sb_ensure_subscriber", mock.AsyncMock(return_value={})), \
             mock.patch.object(bot, "supabase_get_user_slot", side_effect=fake_get_slot), \
             mock.patch.object(bot, "supabase_upsert_slot", side_effect=fake_upsert_slot) as upsert_mock, \
             mock.patch.object(bot.aggregator, "sb_get_bonus_balance", mock.AsyncMock(return_value=1000)), \
             mock.patch.object(bot, "send_message", send_msg_mock):
            # 1st registration: creates pending slot and notifies admin with activate button
            status1, body1, headers1 = await self._call_post_register(
                self._signed_headers(),
                {"ride_id": "weekend_ny_2027", "group": "shosse"},
            )
            self.assertEqual(status1, 200)
            self._assert_cors(headers1)
            self.assertTrue(body1["ok"])
            self.assertFalse(body1["already_exists"])
            self.assertEqual(body1["status"], "pending")
            self.assertEqual(body1["slot"]["slot_id"], "weekend_ny_2027")
            self.assertEqual(body1["slot"]["group"], "shosse")
            self.assertNotIn("base_location", body1["slot"])
            self.assertEqual(upsert_mock.call_count, 1)
            self.assertEqual(send_msg_mock.call_count, 1)

            # Verify admin notification target, text, and inline button
            admin_call = send_msg_mock.call_args
            self.assertEqual(admin_call.args[1], 303365656)
            self.assertIn("Abhaz Band Weekend: New Year 2027", admin_call.args[2])
            self.assertIn("Шоссе", admin_call.args[2])
            kb = admin_call.kwargs["reply_markup"]["inline_keyboard"]
            self.assertEqual(kb[0][0]["text"], "✅ Активировать слот")
            self.assertEqual(kb[0][0]["callback_data"], f"slot_activate:{self.RIDER['id']}:weekend_ny_2027")

            # 2nd registration while pending: idempotent, no duplicate insert, no second admin alert
            status2, body2, _ = await self._call_post_register(
                self._signed_headers(),
                {"ride_id": "weekend_ny_2027", "group": "shosse"},
            )
            self.assertEqual(status2, 200)
            self.assertTrue(body2["ok"])
            self.assertTrue(body2["already_exists"])
            self.assertEqual(body2["status"], "pending")
            self.assertEqual(upsert_mock.call_count, 1)
            self.assertEqual(send_msg_mock.call_count, 1)

            # Simulate slot activation -> confirmed, then retry registration: must NOT downgrade to pending
            db_slots[(self.RIDER["id"], "weekend_ny_2027")]["status"] = "confirmed"
            status3, body3, _ = await self._call_post_register(
                self._signed_headers(),
                {"ride_id": "weekend_ny_2027", "group": "gravel"},
            )
            self.assertEqual(status3, 200)
            self.assertTrue(body3["already_exists"])
            self.assertEqual(body3["status"], "confirmed")
            self.assertEqual(db_slots[(self.RIDER["id"], "weekend_ny_2027")]["status"], "confirmed")
            self.assertEqual(upsert_mock.call_count, 1)
            self.assertEqual(send_msg_mock.call_count, 1)

    async def test_slot_activate_callback_confirms_slot_and_notifies_participant(self):
        pending_slot = {
            "id": 77,
            "telegram_id": self.RIDER["id"],
            "username": self.RIDER["username"],
            "slot_id": "weekend_ny_2027",
            "slot_type": "weekend",
            "slot_title": "Abhaz Band Weekend: New Year 2027",
            "status": "pending",
            "tariff_note": "Группа: Шоссе",
            "total_amount": 10000,
            "paid_amount": 0,
        }
        activated_slot = dict(pending_slot, status="confirmed")

        edit_mock = mock.AsyncMock()
        tg_req_mock = mock.AsyncMock()
        user_notify_mock = mock.AsyncMock()

        with mock.patch.object(bot, "ADMIN_ID", 303365656), \
             mock.patch.object(bot, "supabase_activate_slot", mock.AsyncMock(return_value=(True, activated_slot, "OK"))) as act_mock, \
             mock.patch.object(bot, "edit_message", edit_mock), \
             mock.patch.object(bot, "tg_request", tg_req_mock), \
             mock.patch.object(bot, "send_message_to_user_topic", user_notify_mock):
            # Non-admin must be blocked
            denied = await bot.handle_slot_activate_callback(
                session=_DummySession(),
                actor_user_id=999999,
                chat_id=303365656,
                msg_id=100,
                cb_id="cb1",
                data=f"slot_activate:{self.RIDER['id']}:weekend_ny_2027",
                orig_text="Новая заявка",
            )
            self.assertFalse(denied)
            act_mock.assert_not_called()

            # Admin activates slot
            ok = await bot.handle_slot_activate_callback(
                session=_DummySession(),
                actor_user_id=303365656,
                chat_id=303365656,
                msg_id=100,
                cb_id="cb2",
                data=f"slot_activate:{self.RIDER['id']}:weekend_ny_2027",
                orig_text="Новая заявка",
            )
            self.assertTrue(ok)
            act_mock.assert_awaited_once()
            edit_mock.assert_awaited_once()
            user_notify_mock.assert_awaited_once()

            notify_args = user_notify_mock.call_args
            self.assertEqual(notify_args.args[1], self.RIDER["id"])
            notify_text = notify_args.args[3]
            self.assertIn("Слот активирован", notify_text)
            self.assertIn("Abhaz Band", notify_text)
            self.assertIn("помощнике", notify_text)
            self.assertIn("чек-лист", notify_text)

    async def test_assistant_cabinet_slots_ui_hides_base_before_activation_and_shows_after(self):
        pending_slot = {
            "slot_id": "weekend_ny_2027",
            "slot_type": "weekend",
            "slot_title": "Abhaz Band Weekend: New Year 2027",
            "status": "pending",
            "tariff_note": "Группа: Шоссе",
        }
        confirmed_slot = dict(pending_slot, status="confirmed", total_amount=10000, paid_amount=10000)

        with mock.patch.dict(os.environ, {"BASE_LOCATION_TEXT": "SECRET_BASE_POINT_GAGRA", "BASE_LOCATION_URL": "https://maps.example/gagra"}, clear=False), \
             mock.patch.object(bot.aggregator, "sb_list_slot_payments", mock.AsyncMock(return_value=[])):
            with mock.patch.object(bot, "supabase_list_user_slots_all", mock.AsyncMock(return_value=[pending_slot])):
                text_pending, _ = await bot.build_profile_slots_ui(_DummySession(), self.RIDER["id"])
            self.assertIn("Заявка отправлена, ждём подтверждения", text_pending)
            self.assertNotIn("SECRET_BASE_POINT_GAGRA", text_pending)

            with mock.patch.object(bot, "supabase_list_user_slots_all", mock.AsyncMock(return_value=[confirmed_slot])):
                text_confirmed, _ = await bot.build_profile_slots_ui(_DummySession(), self.RIDER["id"])
            self.assertIn("Слот активен", text_confirmed)
            self.assertIn("SECRET_BASE_POINT_GAGRA", text_confirmed)
            self.assertIn("Паспорт РФ (для границы Псоу)", text_confirmed)
            self.assertIn("Наличные на обед в форелевом хозяйстве", text_confirmed)


class TestWeekendDataAndGpxIntegrity(unittest.TestCase):
    def test_weekend_ny_2027_parsed_from_data_js_and_gpx_files_exist(self):
        data_js = (REPO_ROOT / "js" / "data.js").read_text(encoding="utf-8")
        _, parsed_rides = bot.parse_js_data(data_js)

        for date_key in ("2027-01-02", "2027-01-03"):
            self.assertIn(date_key, parsed_rides)
            self.assertEqual(parsed_rides[date_key]["id"], "weekend_ny_2027")
            self.assertEqual(parsed_rides[date_key]["title"], "Abhaz Band Weekend: New Year 2027")
            self.assertEqual(parsed_rides[date_key]["rtype"], "weekend")

        # Verify exact case-sensitive GPX files exist in Gpx/
        for gpx_rel in (
            "Gpx/Pitsunda_shosse.gpx",
            "Gpx/Pitsunda_gravel.gpx",
            "Gpx/Mussera_shosse.gpx",
            "Gpx/Mussera_gravel.gpx",
        ):
            self.assertTrue((REPO_ROOT / gpx_rel).is_file(), f"Missing GPX file: {gpx_rel}")


if __name__ == "__main__":
    unittest.main()
