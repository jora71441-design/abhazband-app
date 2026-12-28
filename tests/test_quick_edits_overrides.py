import json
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


class TestOverridesAndQuickEdits(unittest.IsolatedAsyncioTestCase):
    TEST_TOKEN = "123456789:TEST_TOKEN_PR4_OVERRIDES"
    RIDER = {"id": 555777888, "username": "gagra_rider", "first_name": "Алексей"}

    def setUp(self):
        bot.invalidate_overrides_cache(clear_values=True)
        bot.PENDING_INPUT.clear()

    def tearDown(self):
        bot.invalidate_overrides_cache(clear_values=True)
        bot.PENDING_INPUT.clear()

    def _assert_cors(self, headers):
        for k, v in EXPECTED_CORS_HEADERS.items():
            self.assertEqual(headers.get(k), v, f"CORS mismatch for {k}")

    async def _call_get_overrides(self):
        if HAS_REAL_AIOHTTP:
            app = bot.create_web_app(include_lifecycle=False)
            async with aiohttp_test_utils.TestClient(aiohttp_test_utils.TestServer(app)) as client:
                resp = await client.get("/api/overrides")
                return resp.status, await resp.json(), resp.headers
        req = bot.web.Request(method="GET", path="/api/overrides", headers={})
        resp = await bot.api_cors_middleware(req, bot.api_overrides_get)
        return resp.status, json.loads(resp.text), resp.headers

    async def _call_get_cabinet(self, headers):
        if HAS_REAL_AIOHTTP:
            app = bot.create_web_app(include_lifecycle=False)
            async with aiohttp_test_utils.TestClient(aiohttp_test_utils.TestServer(app)) as client:
                resp = await client.get("/api/cabinet", headers=headers)
                return resp.status, await resp.json(), resp.headers
        req = bot.web.Request(method="GET", path="/api/cabinet", headers=headers)
        resp = await bot.api_cors_middleware(req, bot.api_cabinet_get)
        return resp.status, json.loads(resp.text), resp.headers

    def test_weekend_ny_2027_base_price_is_8000_everywhere(self):
        data_js = (REPO_ROOT / "js" / "data.js").read_text(encoding="utf-8")
        self.assertIn('"price": "8 000 ₽ за 2 дня"', data_js)
        self.assertIn('"priceAmount": 8000', data_js)

        _, parsed_rides = bot.parse_js_data(data_js)
        self.assertEqual(parsed_rides["2027-01-02"]["price"], "8 000 ₽ за 2 дня")
        self.assertEqual(parsed_rides["2027-01-02"]["price_amount"], 8000)

        pricing = bot.get_effective_event_pricing("weekend_ny_2027")
        self.assertEqual(pricing["price_amount"], 8000)
        self.assertEqual(pricing["prepay_amount"], 4000)
        self.assertEqual(pricing["price_label"], "8 000 ₽ за 2 дня")

    def test_sql_migration_defines_both_tables_and_public_select(self):
        sql_path = REPO_ROOT / "sql" / "overrides_migration.sql"
        self.assertTrue(sql_path.is_file(), "sql/overrides_migration.sql must exist")
        sql = sql_path.read_text(encoding="utf-8")
        self.assertIn("CREATE TABLE IF NOT EXISTS public.events_overrides", sql)
        self.assertIn("CREATE TABLE IF NOT EXISTS public.tracks_overrides", sql)
        self.assertIn("FOR SELECT", sql)
        self.assertIn("TO anon", sql)

    async def test_missing_overrides_tables_fallback_silently_to_defaults(self):
        class _MissingTableSession:
            def get(self, url, headers=None, timeout=10):
                return _FakeHttpResp(
                    status=404,
                    text_data='{"code":"PGRST205","message":"Could not find the table \'public.events_overrides\' in the schema cache"}',
                )

        with mock.patch.object(bot, "SUPABASE_URL", "https://example.supabase.co"), \
             mock.patch.object(bot, "SUPABASE_SERVICE_KEY", "service-key"):
            ov = await bot.get_overrides_cached(_MissingTableSession(), force_refresh=True)

        self.assertEqual(ov, {"events": {}, "tracks": {}})
        pricing = bot.get_effective_event_pricing("weekend_ny_2027", event_overrides=ov["events"])
        self.assertEqual(pricing["price_amount"], 8000)
        self.assertEqual(pricing["prepay_amount"], 4000)

    async def test_api_overrides_endpoint_returns_events_and_tracks_with_cors(self):
        fake_ov = {
            "events": {
                "weekend_ny_2027": {
                    "event_id": "weekend_ny_2027",
                    "price_amount": 9000,
                    "prepay_amount": 4500,
                    "price_label": "9 000 ₽ за 2 дня",
                }
            },
            "tracks": {
                "mussera_shosse": {
                    "track_id": "mussera_shosse",
                    "komoot_url": "https://www.komoot.com/tour/999000111",
                    "gpx_path": "Gpx/Mussera_shosse.gpx",
                    "title": "Мюссера — Шоссе",
                }
            },
        }
        with mock.patch.object(bot, "ClientSession", _DummySession), \
             mock.patch.object(bot, "get_overrides_cached", mock.AsyncMock(return_value=fake_ov)):
            status, body, headers = await self._call_get_overrides()

        self.assertEqual(status, 200)
        self._assert_cors(headers)
        self.assertTrue(body["ok"])
        self.assertEqual(body["events"]["weekend_ny_2027"]["price_amount"], 9000)
        self.assertEqual(body["tracks"]["mussera_shosse"]["komoot_url"], "https://www.komoot.com/tour/999000111")

    async def test_event_price_override_propagates_to_register_cabinet_profile_and_announcement(self):
        override_events = {
            "weekend_ny_2027": {
                "event_id": "weekend_ny_2027",
                "price_amount": 9000,
                "prepay_amount": 4500,
                "price_label": "9 000 ₽ за 2 дня",
            }
        }
        fake_ov = {"events": override_events, "tracks": {}}

        # 1) Announcement payload reflects overridden price
        events = bot.get_upcoming_events_for_broadcast(limit=10, today_iso="2026-12-27")
        wk = next(e for e in events if e["id"] == "weekend_ny_2027")
        ann = bot.build_event_announcement_payload(wk, event_overrides=override_events)
        self.assertIn("9 000 ₽ за 2 дня", ann["text"])

        # 2) Registration notification shows dynamic 50% prepayment (4 500 ₽)
        send_msg_mock = mock.AsyncMock(return_value={"ok": True})
        with mock.patch.object(bot, "ADMIN_ID", 303365656), \
             mock.patch.object(bot, "get_overrides_cached", mock.AsyncMock(return_value=fake_ov)), \
             mock.patch.object(bot, "supabase_get_user_slot", mock.AsyncMock(return_value=None)), \
             mock.patch.object(bot, "sb_ensure_subscriber", mock.AsyncMock(return_value={})), \
             mock.patch.object(bot, "supabase_upsert_slot", mock.AsyncMock(return_value=(True, "OK"))), \
             mock.patch.object(bot.aggregator, "sb_get_bonus_balance", mock.AsyncMock(return_value=0)), \
             mock.patch.object(bot, "send_message", send_msg_mock):
            ok, res = await bot.register_user_ride_slot(
                session=_DummySession(),
                telegram_id=self.RIDER["id"],
                username=self.RIDER["username"],
                first_name=self.RIDER["first_name"],
                ride_id="weekend_ny_2027",
                group_code="shosse",
            )
        self.assertTrue(ok)
        self.assertEqual(res["slot"]["total_amount"], 9000)
        kb = send_msg_mock.call_args.kwargs["reply_markup"]["inline_keyboard"]
        self.assertEqual(kb[1][0]["text"], "💳 Предоплата 50% (4 500 ₽)")

        # 3) Cabinet API & assistant profile slots UI compute remainder from overridden total (9000 - 4500 = 4500)
        slot_row = {
            "id": 51,
            "telegram_id": self.RIDER["id"],
            "username": self.RIDER["username"],
            "slot_id": "weekend_ny_2027",
            "slot_type": "weekend",
            "slot_title": "Abhaz Band Weekend: New Year 2027",
            "status": "confirmed",
            "tariff_note": "Группа: Шоссе",
            "total_amount": 8000,
            "paid_amount": 4500,
        }
        init_data = _build_signed_init_data(self.TEST_TOKEN, self.RIDER)
        with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN), \
             mock.patch.object(bot, "ClientSession", _DummySession), \
             mock.patch.object(bot, "sb_get_subscriber", mock.AsyncMock(return_value={"user_id": self.RIDER["id"], "first_name": "Алексей"})), \
             mock.patch.object(bot, "supabase_list_user_slots_all", mock.AsyncMock(return_value=[slot_row])), \
             mock.patch.object(bot, "get_overrides_cached", mock.AsyncMock(return_value=fake_ov)), \
             mock.patch.object(bot.aggregator, "sb_list_slot_payments", mock.AsyncMock(return_value=[])):
            status, body, _ = await self._call_get_cabinet({"X-Telegram-Init-Data": init_data})
            self.assertEqual(status, 200)
            self.assertEqual(body["weekend_ny_2027"]["total_amount"], 9000)
            self.assertEqual(body["weekend_ny_2027"]["paid_amount"], 4500)
            self.assertEqual(body["weekend_ny_2027"]["remaining_amount"], 4500)

            ui_text, _ = await bot.build_profile_slots_ui(_DummySession(), self.RIDER["id"])
            self.assertIn("4 500 ₽", ui_text)
            self.assertIn("9 000 ₽", ui_text)

    async def test_panel_quick_edits_price_and_komoot_flows_with_validation_and_cancel(self):
        # Verify /panel includes Quick Edits button while preserving existing rollback button
        panel_buttons = [btn["callback_data"] for row in bot.admin_panel_keyboard()["inline_keyboard"] for btn in row if "callback_data" in btn]
        self.assertIn("qe_home", panel_buttons)
        self.assertIn("sys_rb_ask", panel_buttons)
        self.assertIn("ev_bc_start", panel_buttons)

        edit_mock = mock.AsyncMock()
        send_mock = mock.AsyncMock(return_value={"ok": True})
        tg_req_mock = mock.AsyncMock()
        upsert_ev_mock = mock.AsyncMock(return_value=(True, {"event_id": "weekend_ny_2027", "price_amount": 8500}, "OK"))
        upsert_tr_mock = mock.AsyncMock(return_value=(True, {"track_id": "mussera_shosse", "komoot_url": "https://www.komoot.com/tour/555555"}, "OK"))

        with mock.patch.object(bot, "ADMIN_ID", 303365656), \
             mock.patch.object(bot, "edit_message", edit_mock), \
             mock.patch.object(bot, "send_message", send_mock), \
             mock.patch.object(bot, "tg_request", tg_req_mock), \
             mock.patch.object(bot, "get_overrides_cached", mock.AsyncMock(return_value={"events": {}, "tracks": {}})), \
             mock.patch.object(bot, "sb_upsert_event_override", upsert_ev_mock), \
             mock.patch.object(bot, "sb_upsert_track_override", upsert_tr_mock):
            # Non-admin denied
            self.assertFalse(await bot.handle_quick_edits_callback(_DummySession(), 1, 10, "cb0", 999, "qe_home"))

            # Open Quick Edits home -> Prices -> pick weekend_ny_2027
            self.assertTrue(await bot.handle_quick_edits_callback(_DummySession(), 303365656, 10, "cb1", 303365656, "qe_home"))
            self.assertTrue(await bot.handle_quick_edits_callback(_DummySession(), 303365656, 10, "cb2", 303365656, "qe_prices"))
            self.assertTrue(await bot.handle_quick_edits_callback(_DummySession(), 303365656, 10, "cb3", 303365656, "qe_price_pick:weekend_ny_2027"))
            self.assertEqual(bot.PENDING_INPUT[303365656]["mode"], "qe_set_price")
            # Cancel button must be present on prompt
            prompt_kb = edit_mock.call_args.args[4]["inline_keyboard"]
            self.assertEqual(prompt_kb[0][0]["callback_data"], "qe_cancel")

            # Invalid price text -> rejected, stays in pending mode
            pending = bot.PENDING_INPUT.pop(303365656)
            handled_bad = await bot.handle_quick_edits_text_input(_DummySession(), 303365656, 303365656, "abc", pending)
            self.assertTrue(handled_bad)
            upsert_ev_mock.assert_not_called()
            self.assertEqual(bot.PENDING_INPUT[303365656]["mode"], "qe_set_price")

            # Valid price text -> saves 8500 / 4250 with preserved suffix «за 2 дня»
            pending = bot.PENDING_INPUT.pop(303365656)
            handled_ok = await bot.handle_quick_edits_text_input(_DummySession(), 303365656, 303365656, "8500", pending)
            self.assertTrue(handled_ok)
            upsert_ev_mock.assert_awaited_once()
            ev_kwargs = upsert_ev_mock.call_args.kwargs
            self.assertEqual(ev_kwargs["event_id"], "weekend_ny_2027")
            self.assertEqual(ev_kwargs["price_amount"], 8500)
            self.assertEqual(ev_kwargs["prepay_amount"], 4250)
            self.assertEqual(ev_kwargs["price_label"], "8 500 ₽ за 2 дня")
            confirm_text = send_mock.call_args.args[2]
            self.assertIn("8 500 ₽ за 2 дня", confirm_text)
            self.assertIn("4 250 ₽", confirm_text)

            # Tracks branch -> pick mussera_shosse -> invalid URL rejected -> valid https:// saved
            self.assertTrue(await bot.handle_quick_edits_callback(_DummySession(), 303365656, 10, "cb4", 303365656, "qe_tracks"))
            tracks_kb = edit_mock.call_args.args[4]["inline_keyboard"]
            track_cbs = [r[0]["callback_data"] for r in tracks_kb]
            for expected_tid in ("pitsunda_shosse", "pitsunda_gravel", "mussera_shosse", "mussera_gravel"):
                self.assertIn(f"qe_track_pick:{expected_tid}", track_cbs)

            self.assertTrue(await bot.handle_quick_edits_callback(_DummySession(), 303365656, 10, "cb5", 303365656, "qe_track_pick:mussera_shosse"))
            self.assertEqual(bot.PENDING_INPUT[303365656]["mode"], "qe_set_komoot")

            pending_tr = bot.PENDING_INPUT.pop(303365656)
            await bot.handle_quick_edits_text_input(_DummySession(), 303365656, 303365656, "http://komoot.com/tour/123", pending_tr)
            upsert_tr_mock.assert_not_called()
            self.assertEqual(bot.PENDING_INPUT[303365656]["mode"], "qe_set_komoot")

            pending_tr = bot.PENDING_INPUT.pop(303365656)
            await bot.handle_quick_edits_text_input(_DummySession(), 303365656, 303365656, "https://www.komoot.com/tour/555555", pending_tr)
            upsert_tr_mock.assert_awaited_once()
            self.assertEqual(upsert_tr_mock.call_args.kwargs["track_id"], "mussera_shosse")
            self.assertEqual(upsert_tr_mock.call_args.kwargs["komoot_url"], "https://www.komoot.com/tour/555555")

            # Cancel clears pending without saving
            bot.PENDING_INPUT[303365656] = {"mode": "qe_set_price", "event_id": "weekend_ny_2027"}
            self.assertTrue(await bot.handle_quick_edits_callback(_DummySession(), 303365656, 10, "cb6", 303365656, "qe_cancel"))
            self.assertNotIn(303365656, bot.PENDING_INPUT)


if __name__ == "__main__":
    unittest.main()
