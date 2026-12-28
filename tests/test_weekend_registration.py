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

    async def _call_post_slot_group(self, headers, payload):
        if HAS_REAL_AIOHTTP:
            app = bot.create_web_app(include_lifecycle=False)
            async with aiohttp_test_utils.TestClient(aiohttp_test_utils.TestServer(app)) as client:
                resp = await client.post("/api/slots/group", headers=headers, json=payload)
                return resp.status, await resp.json(), resp.headers
        req = bot.web.Request(
            method="POST",
            path="/api/slots/group",
            headers=headers,
            body=json.dumps(payload),
        )
        resp = await bot.api_cors_middleware(req, bot.api_slot_group_post)
        return resp.status, json.loads(resp.text), resp.headers

    async def test_register_creates_pending_slot_notifies_admin_and_prevents_duplicates(self):
        # In-memory store simulating user_slots keyed by (telegram_id, slot_id)
        db_slots = {}

        async def fake_get_slot(_session, tid, sid):
            return db_slots.get((int(tid), str(sid)))

        async def fake_upsert_slot(
            session,
            telegram_id,
            username,
            slot_id,
            slot_type,
            slot_title,
            status="confirmed",
            tariff_note=None,
            total_amount=None,
            paid_amount=None,
        ):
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
                "paid_amount": int(paid_amount or 0),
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
            # 1st registration: creates pending slot and notifies admin with 3 activation mode buttons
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

            # Verify admin notification target, text, and 3 inline activation buttons
            admin_call = send_msg_mock.call_args
            self.assertEqual(admin_call.args[1], 303365656)
            self.assertIn("Abhaz Band Weekend: New Year 2027", admin_call.args[2])
            self.assertIn("Шоссе", admin_call.args[2])
            kb = admin_call.kwargs["reply_markup"]["inline_keyboard"]
            self.assertGreaterEqual(len(kb), 3)
            self.assertEqual(kb[0][0]["text"], "✅ Активировать (100% оплачено)")
            self.assertEqual(kb[0][0]["callback_data"], f"slot_act_full:{self.RIDER['id']}:weekend_ny_2027")
            self.assertEqual(kb[1][0]["text"], "💳 Предоплата 50% (4 000 ₽)")
            self.assertEqual(kb[1][0]["callback_data"], f"slot_act_half:{self.RIDER['id']}:weekend_ny_2027")
            self.assertEqual(kb[2][0]["text"], "🎁 Без оплаты / Свой")
            self.assertEqual(kb[2][0]["callback_data"], f"slot_act_free:{self.RIDER['id']}:weekend_ny_2027")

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

    async def test_three_activation_modes_and_pay_full_top_up(self):
        # Stateful fake Supabase store to verify full lifecycle across 3 modes + 100% top-up
        store = {}

        def _reset_pending():
            store[(self.RIDER["id"], "weekend_ny_2027")] = {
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

        async def fake_get_slot(_session, tid, sid):
            row = store.get((int(tid), str(sid)))
            return dict(row) if row else None

        async def fake_upsert_slot(
            session,
            telegram_id,
            username,
            slot_id,
            slot_type,
            slot_title,
            status="confirmed",
            tariff_note=None,
            total_amount=None,
            paid_amount=None,
        ):
            store[(int(telegram_id), str(slot_id))] = {
                "id": 77,
                "telegram_id": int(telegram_id),
                "username": username,
                "slot_id": slot_id,
                "slot_type": slot_type,
                "slot_title": slot_title,
                "status": status,
                "tariff_note": tariff_note or "",
                "total_amount": int(total_amount or 0),
                "paid_amount": int(paid_amount or 0),
            }
            return True, "OK"

        with mock.patch.object(bot, "ADMIN_ID", 303365656), \
             mock.patch.object(bot, "supabase_get_user_slot", side_effect=fake_get_slot), \
             mock.patch.object(bot, "supabase_upsert_slot", side_effect=fake_upsert_slot):
            # 0) Non-admin must be blocked
            _reset_pending()
            tg_req_mock = mock.AsyncMock()
            with mock.patch.object(bot, "tg_request", tg_req_mock):
                denied = await bot.handle_slot_activate_callback(
                    session=_DummySession(),
                    actor_user_id=999999,
                    chat_id=303365656,
                    msg_id=100,
                    cb_id="cb_deny",
                    data=f"slot_act_full:{self.RIDER['id']}:weekend_ny_2027",
                    orig_text="Новая заявка",
                )
            self.assertFalse(denied)
            self.assertEqual(store[(self.RIDER["id"], "weekend_ny_2027")]["status"], "pending")

            # 1) Mode: full (100% paid)
            _reset_pending()
            edit_full = mock.AsyncMock()
            notify_full = mock.AsyncMock()
            with mock.patch.object(bot, "edit_message", edit_full), \
                 mock.patch.object(bot, "tg_request", mock.AsyncMock()), \
                 mock.patch.object(bot, "send_message_to_user_topic", notify_full):
                ok_full = await bot.handle_slot_activate_callback(
                    session=_DummySession(),
                    actor_user_id=303365656,
                    chat_id=303365656,
                    msg_id=101,
                    cb_id="cb_full",
                    data=f"slot_act_full:{self.RIDER['id']}:weekend_ny_2027",
                    orig_text="Новая заявка",
                )
            self.assertTrue(ok_full)
            row_full = store[(self.RIDER["id"], "weekend_ny_2027")]
            self.assertEqual(row_full["status"], "confirmed")
            self.assertEqual(row_full["total_amount"], 10000)
            self.assertEqual(row_full["paid_amount"], 10000)
            self.assertIsNone(edit_full.call_args.kwargs.get("reply_markup"))
            notify_text = notify_full.call_args.args[3]
            self.assertIn("Слот активирован", notify_text)
            self.assertIn("оплачено полностью", notify_text)
            self.assertIn("помощнике", notify_text)

            # 2) Mode: half (50% prepay) -> keeps «✅ Доплачено 100%» button -> then top-up to 100%
            _reset_pending()
            edit_half = mock.AsyncMock()
            notify_half = mock.AsyncMock()
            with mock.patch.object(bot, "edit_message", edit_half), \
                 mock.patch.object(bot, "tg_request", mock.AsyncMock()), \
                 mock.patch.object(bot, "send_message_to_user_topic", notify_half):
                ok_half = await bot.handle_slot_activate_callback(
                    session=_DummySession(),
                    actor_user_id=303365656,
                    chat_id=303365656,
                    msg_id=102,
                    cb_id="cb_half",
                    data=f"slot_act_half:{self.RIDER['id']}:weekend_ny_2027",
                    orig_text="Новая заявка",
                )
            self.assertTrue(ok_half)
            row_half = store[(self.RIDER["id"], "weekend_ny_2027")]
            self.assertEqual(row_half["status"], "confirmed")
            self.assertEqual(row_half["total_amount"], 10000)
            self.assertEqual(row_half["paid_amount"], 5000)
            rm_half = edit_half.call_args.kwargs.get("reply_markup")
            self.assertIsNotNone(rm_half)
            self.assertEqual(rm_half["inline_keyboard"][0][0]["text"], "✅ Доплачено 100%")
            self.assertEqual(
                rm_half["inline_keyboard"][0][0]["callback_data"],
                f"slot_pay_full:{self.RIDER['id']}:weekend_ny_2027",
            )

            # Admin clicks «✅ Доплачено 100%»
            edit_topup = mock.AsyncMock()
            notify_topup = mock.AsyncMock()
            with mock.patch.object(bot, "edit_message", edit_topup), \
                 mock.patch.object(bot, "tg_request", mock.AsyncMock()), \
                 mock.patch.object(bot, "send_message_to_user_topic", notify_topup):
                ok_topup = await bot.handle_slot_pay_full_callback(
                    session=_DummySession(),
                    actor_user_id=303365656,
                    chat_id=303365656,
                    msg_id=102,
                    cb_id="cb_topup",
                    data=f"slot_pay_full:{self.RIDER['id']}:weekend_ny_2027",
                    orig_text="Новая заявка (предоплата 50%)",
                )
            self.assertTrue(ok_topup)
            row_paid = store[(self.RIDER["id"], "weekend_ny_2027")]
            self.assertEqual(row_paid["paid_amount"], 10000)
            self.assertEqual(row_paid["total_amount"], 10000)
            self.assertIsNone(edit_topup.call_args.kwargs.get("reply_markup"))
            self.assertIn("Оплата по слоту закрыта на 100%", notify_topup.call_args.args[3])

            # 3) Mode: free (payment_exempt=True)
            _reset_pending()
            edit_free = mock.AsyncMock()
            notify_free = mock.AsyncMock()
            with mock.patch.object(bot, "edit_message", edit_free), \
                 mock.patch.object(bot, "tg_request", mock.AsyncMock()), \
                 mock.patch.object(bot, "send_message_to_user_topic", notify_free):
                ok_free = await bot.handle_slot_activate_callback(
                    session=_DummySession(),
                    actor_user_id=303365656,
                    chat_id=303365656,
                    msg_id=103,
                    cb_id="cb_free",
                    data=f"slot_act_free:{self.RIDER['id']}:weekend_ny_2027",
                    orig_text="Новая заявка",
                )
            self.assertTrue(ok_free)
            row_free = store[(self.RIDER["id"], "weekend_ny_2027")]
            self.assertEqual(row_free["status"], "confirmed")
            self.assertEqual(row_free["total_amount"], 0)
            self.assertEqual(row_free["paid_amount"], 0)
            self.assertIn("Без оплаты", row_free["tariff_note"])
            self.assertTrue(bot._extract_slot_payment_exempt(row_free))

    async def test_payment_exempt_hides_payment_block_in_cabinet_and_assistant(self):
        exempt_slot = {
            "id": 90,
            "telegram_id": self.RIDER["id"],
            "username": self.RIDER["username"],
            "slot_id": "weekend_ny_2027",
            "slot_type": "weekend",
            "slot_title": "Abhaz Band Weekend: New Year 2027",
            "status": "confirmed",
            "tariff_note": "Группа: Гравел • Без оплаты",
            "total_amount": 10000,
            "paid_amount": 0,
        }
        with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN), \
             mock.patch.object(bot, "ClientSession", _DummySession), \
             mock.patch.object(bot, "sb_get_subscriber", mock.AsyncMock(return_value={"user_id": self.RIDER["id"], "first_name": "Дмитрий"})), \
             mock.patch.object(bot, "supabase_list_user_slots_all", mock.AsyncMock(return_value=[exempt_slot])), \
             mock.patch.object(bot.aggregator, "sb_list_slot_payments", mock.AsyncMock(return_value=[])):
            status, body, _ = await self._call_get_cabinet(self._signed_headers())
            self.assertEqual(status, 200)
            wk = body["weekend_ny_2027"]
            self.assertTrue(wk["payment_exempt"])
            self.assertEqual(wk["total_amount"], 0)
            self.assertEqual(wk["paid_amount"], 0)
            self.assertEqual(wk["group"], "gravel")

            ui_text, _ = await bot.build_profile_slots_ui(_DummySession(), self.RIDER["id"])
            self.assertIn("Слот активен", ui_text)
            self.assertNotIn("Оплачено:", ui_text)
            self.assertNotIn("Остаток:", ui_text)

    async def test_api_slot_group_switch_updates_group_and_preserves_payment_and_exempt(self):
        slot_row = {
            "id": 88,
            "telegram_id": self.RIDER["id"],
            "username": self.RIDER["username"],
            "slot_id": "weekend_ny_2027",
            "slot_type": "weekend",
            "slot_title": "Abhaz Band Weekend: New Year 2027",
            "status": "confirmed",
            "tariff_note": "Группа: Шоссе • Без оплаты",
            "total_amount": 0,
            "paid_amount": 0,
        }

        async def fake_get_slot(_session, _tid, _sid):
            return dict(slot_row)

        async def fake_upsert_slot(
            session,
            telegram_id,
            username,
            slot_id,
            slot_type,
            slot_title,
            status="confirmed",
            tariff_note=None,
            total_amount=None,
            paid_amount=None,
        ):
            slot_row["status"] = status
            slot_row["tariff_note"] = tariff_note or ""
            slot_row["total_amount"] = int(total_amount or 0)
            slot_row["paid_amount"] = int(paid_amount or 0)
            return True, "OK"

        with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN), \
             mock.patch.object(bot, "ClientSession", _DummySession), \
             mock.patch.object(bot, "supabase_get_user_slot", side_effect=fake_get_slot), \
             mock.patch.object(bot, "supabase_upsert_slot", side_effect=fake_upsert_slot):
            # Unauthorized
            st_unauth, _, _ = await self._call_post_slot_group({}, {"slot_id": "weekend_ny_2027", "group": "gravel"})
            self.assertEqual(st_unauth, 401)

            # Invalid group
            st_bad, _, _ = await self._call_post_slot_group(
                self._signed_headers(),
                {"slot_id": "weekend_ny_2027", "group": "invalid_grp"},
            )
            self.assertEqual(st_bad, 400)

            # Valid switch shosse -> gravel
            st_ok, body_ok, headers_ok = await self._call_post_slot_group(
                self._signed_headers(),
                {"slot_id": "weekend_ny_2027", "group": "gravel"},
            )
            self.assertEqual(st_ok, 200)
            self._assert_cors(headers_ok)
            self.assertTrue(body_ok["ok"])
            self.assertEqual(body_ok["slot"]["group"], "gravel")
            self.assertEqual(body_ok["slot"]["group_label"], "Гравел")
            self.assertTrue(body_ok["slot"]["payment_exempt"])
            self.assertIn("Гравел", slot_row["tariff_note"])
            self.assertIn("Без оплаты", slot_row["tariff_note"])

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


class _FakeHttpResp:
    def __init__(self, status=200, json_data=None, text_data=""):
        self.status = status
        self._json = json_data
        self._text = text_data

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        return self._json

    async def text(self):
        return self._text


class TestSlotPersistenceAndEventBroadcast(unittest.IsolatedAsyncioTestCase):
    async def test_supabase_upsert_slot_retries_without_missing_column_and_encodes_payment(self):
        sent_payloads = []

        class _FakeSession:
            def post(self, url, headers=None, json=None, timeout=15):
                sent_payloads.append(dict(json or {}))
                if len(sent_payloads) == 1:
                    return _FakeHttpResp(
                        status=400,
                        text_data='{"code":"PGRST204","message":"Could not find the \'paid_amount\' column of \'user_slots\'"}',
                    )
                return _FakeHttpResp(status=201, json_data=[json])

        with mock.patch.object(bot, "SUPABASE_URL", "https://example.supabase.co"), \
             mock.patch.object(bot, "SUPABASE_SERVICE_KEY", "service-key"):
            ok, msg = await bot.supabase_upsert_slot(
                session=_FakeSession(),
                telegram_id=555,
                username="rider",
                slot_id="weekend_ny_2027",
                slot_type="weekend",
                slot_title="Abhaz Band Weekend: New Year 2027",
                status="confirmed",
                tariff_note="Группа: Шоссе",
                total_amount=10000,
                paid_amount=5000,
            )

        self.assertTrue(ok, msg)
        self.assertEqual(len(sent_payloads), 2)
        self.assertIn("paid_amount", sent_payloads[0])
        self.assertNotIn("paid_amount", sent_payloads[1])
        self.assertIn("Оплата: 5000/10000", sent_payloads[1]["tariff_note"])

        # Serializing the persisted fallback row restores paid_amount=5000, total_amount=10000
        restored = bot._serialize_cabinet_slot({
            "slot_id": "weekend_ny_2027",
            "slot_type": "weekend",
            "slot_title": "Abhaz Band Weekend: New Year 2027",
            "status": "confirmed",
            "tariff_note": sent_payloads[1]["tariff_note"],
        })
        self.assertEqual(restored["paid_amount"], 5000)
        self.assertEqual(restored["total_amount"], 10000)
        self.assertEqual(restored["group"], "shosse")

    async def test_supabase_list_user_slots_all_deduplicates_preferring_confirmed(self):
        duplicate_rows = [
            {"id": 10, "slot_id": "weekend_ny_2027", "status": "pending", "tariff_note": "Группа: Шоссе"},
            {"id": 11, "slot_id": "weekend_ny_2027", "status": "confirmed", "tariff_note": "Группа: Гравел"},
            {"id": 12, "slot_id": "weekend_ny_2027", "status": "pending", "tariff_note": "Группа: Шоссе"},
            {"id": 13, "slot_id": "cancelled_slot", "status": "rejected", "tariff_note": ""},
        ]

        class _FakeSession:
            def get(self, url, headers=None, timeout=15):
                return _FakeHttpResp(status=200, json_data=duplicate_rows)

        with mock.patch.object(bot, "SUPABASE_URL", "https://example.supabase.co"), \
             mock.patch.object(bot, "SUPABASE_SERVICE_KEY", "service-key"):
            slots = await bot.supabase_list_user_slots_all(_FakeSession(), 555)

        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]["status"], "confirmed")
        self.assertEqual(slots[0]["id"], 11)

    def test_event_announcement_preview_and_audience_filtering(self):
        events = bot.get_upcoming_events_for_broadcast(limit=10, today_iso="2026-12-27")
        wk = next((e for e in events if e["id"] == "weekend_ny_2027"), None)
        self.assertIsNotNone(wk, "weekend_ny_2027 must appear in upcoming events")

        payload = bot.build_event_announcement_payload(wk)
        self.assertEqual(payload["event_id"], "weekend_ny_2027")
        self.assertTrue(
            str(payload["cover_url"]).endswith("/img/weekend_NY_cover.jpeg"),
            f"Unexpected cover_url: {payload['cover_url']}",
        )
        self.assertIn("Abhaz Band Weekend: New Year 2027", payload["text"])
        self.assertIn("помощнике Abhaz Band", payload["text"])
        self.assertNotIn("кэмп", payload["text"].lower())
        btn = payload["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(btn["text"], "📅 Открыть и записаться")
        self.assertIn("startapp=ride_weekend_ny_2027", btn["url"])

        # Audience matching
        self.assertTrue(bot._matches_event_audience({"user_id": 1, "region": "moscow"}, "all"))
        self.assertFalse(bot._matches_event_audience({"user_id": 1, "region": "moscow"}, "sochi_abhazia"))
        self.assertTrue(bot._matches_event_audience({"user_id": 2, "region": "sochi_abhazia"}, "sochi_abhazia"))
        self.assertTrue(bot._matches_event_audience({"user_id": 3, "region": "other", "city": "Адлер"}, "sochi_abhazia"))

    async def test_broadcast_event_announcement_skips_blocked_and_reports_counts(self):
        recipients = [
            {"user_id": 101, "region": "sochi_abhazia"},
            {"user_id": 102, "region": "sochi_abhazia"},
            {"user_id": 103, "region": "sochi_abhazia"},
        ]

        async def fake_send(_session, uid, _payload):
            if uid == 101:
                return True, False
            if uid == 102:
                return False, True  # blocked
            return False, False  # transient error

        mark_blocked = mock.AsyncMock()
        event = {
            "id": "weekend_ny_2027",
            "title": "Abhaz Band Weekend: New Year 2027",
            "rtype": "weekend",
            "date_display": "2–3 января 2027 (Сб–Вс)",
            "cover_image": "img/weekend_NY_cover.jpeg",
        }

        with mock.patch.object(bot, "sb_get_event_broadcast_recipients", mock.AsyncMock(return_value=recipients)), \
             mock.patch.object(bot, "send_event_announcement_to_user", side_effect=fake_send), \
             mock.patch.object(bot, "sb_update_subscriber", mark_blocked):
            stats = await bot.broadcast_event_announcement(_DummySession(), event, audience="sochi_abhazia", sleep_sec=0)

        self.assertEqual(stats, {"total": 3, "sent": 1, "blocked": 1, "errors": 1})
        mark_blocked.assert_awaited_once()
        self.assertEqual(mark_blocked.call_args.args[1], 102)
        self.assertEqual(mark_blocked.call_args.args[2], {"is_blocked": True})

    async def test_handle_event_broadcast_callback_full_admin_flow(self):
        edit_mock = mock.AsyncMock()
        send_msg_mock = mock.AsyncMock(return_value={"ok": True})
        send_preview_mock = mock.AsyncMock(return_value=(True, False))
        tg_req_mock = mock.AsyncMock()
        broadcast_mock = mock.AsyncMock(return_value={"total": 2, "sent": 2, "blocked": 0, "errors": 0})
        bot.PENDING_EVENT_BROADCAST.clear()

        with mock.patch.object(bot, "ADMIN_ID", 303365656), \
             mock.patch.object(bot, "edit_message", edit_mock), \
             mock.patch.object(bot, "send_message", send_msg_mock), \
             mock.patch.object(bot, "send_event_announcement_to_user", send_preview_mock), \
             mock.patch.object(bot, "tg_request", tg_req_mock), \
             mock.patch.object(bot, "sb_get_event_broadcast_recipients", mock.AsyncMock(return_value=[{"user_id": 1}, {"user_id": 2}])), \
             mock.patch.object(bot, "broadcast_event_announcement", broadcast_mock):
            # Non-admin denied
            self.assertFalse(await bot.handle_event_broadcast_callback(_DummySession(), 1, 10, "cb0", 999, "ev_bc_start"))

            # Step 1: event list
            self.assertTrue(await bot.handle_event_broadcast_callback(_DummySession(), 303365656, 10, "cb1", 303365656, "ev_bc_start"))
            # Step 2: pick weekend_ny_2027
            self.assertTrue(await bot.handle_event_broadcast_callback(_DummySession(), 303365656, 10, "cb2", 303365656, "ev_bc_pick:weekend_ny_2027"))
            # Step 3: pick audience -> sends preview + confirm button
            self.assertTrue(await bot.handle_event_broadcast_callback(_DummySession(), 303365656, 10, "cb3", 303365656, "ev_bc_aud:sochi_abhazia"))
            send_preview_mock.assert_awaited_once()
            confirm_kb = send_msg_mock.call_args.kwargs["reply_markup"]["inline_keyboard"]
            self.assertEqual(confirm_kb[0][0]["callback_data"], "ev_bc_send")
            self.assertIn("Запустить рассылку (2 чел.)", confirm_kb[0][0]["text"])
            # Step 4: send broadcast -> reports summary
            self.assertTrue(await bot.handle_event_broadcast_callback(_DummySession(), 303365656, 11, "cb4", 303365656, "ev_bc_send"))
            broadcast_mock.assert_awaited_once()
            final_text = edit_mock.call_args.args[3]
            self.assertIn("Рассылка анонса завершена", final_text)
            self.assertIn("Доставлено: <b>2</b>", final_text)


class TestWeekendDataAndGpxIntegrity(unittest.TestCase):
    def test_weekend_ny_2027_parsed_from_data_js_and_assets_exist(self):
        data_js = (REPO_ROOT / "js" / "data.js").read_text(encoding="utf-8")
        _, parsed_rides = bot.parse_js_data(data_js)

        for date_key in ("2027-01-02", "2027-01-03"):
            self.assertIn(date_key, parsed_rides)
            self.assertEqual(parsed_rides[date_key]["id"], "weekend_ny_2027")
            self.assertEqual(parsed_rides[date_key]["title"], "Abhaz Band Weekend: New Year 2027")
            self.assertEqual(parsed_rides[date_key]["rtype"], "weekend")
            self.assertEqual(parsed_rides[date_key]["cover_image"], "img/weekend_NY_cover.jpeg")

        # Verify updated PR #3 copy in js/data.js
        self.assertIn("2–3 января 2027 (Сб–Вс)", data_js)
        self.assertIn("Фотограф журнала Луч", data_js)
        self.assertIn("Абхазский Start Pack", data_js)

        # Verify event cover and exact case-sensitive GPX files exist
        self.assertTrue((REPO_ROOT / "img" / "weekend_NY_cover.jpeg").is_file())
        for gpx_rel in (
            "Gpx/Pitsunda_shosse.gpx",
            "Gpx/Pitsunda_gravel.gpx",
            "Gpx/Mussera_shosse.gpx",
            "Gpx/Mussera_gravel.gpx",
        ):
            self.assertTrue((REPO_ROOT / gpx_rel).is_file(), f"Missing GPX file: {gpx_rel}")


if __name__ == "__main__":
    unittest.main()
