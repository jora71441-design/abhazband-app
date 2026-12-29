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


class TestGamificationCoreAndApi(unittest.IsolatedAsyncioTestCase):
    TEST_TOKEN = "123456789:TEST_TOKEN_PR6_GAMIFICATION"
    RIDER = {"id": 555999111, "username": "band_rider", "first_name": "Иван"}

    def setUp(self):
        bot.PENDING_INPUT.clear()
        bot.PENDING_XP_AWARD.clear()

    def tearDown(self):
        bot.PENDING_INPUT.clear()
        bot.PENDING_XP_AWARD.clear()

    async def _call_get_cabinet(self, headers):
        if HAS_REAL_AIOHTTP:
            app = bot.create_web_app(include_lifecycle=False)
            async with aiohttp_test_utils.TestClient(aiohttp_test_utils.TestServer(app)) as client:
                resp = await client.get("/api/cabinet", headers=headers)
                return resp.status, await resp.json(), resp.headers
        req = bot.web.Request(method="GET", path="/api/cabinet", headers=headers)
        resp = await bot.api_cors_middleware(req, bot.api_cabinet_get)
        return resp.status, json.loads(resp.text), resp.headers

    def test_five_club_levels_thresholds_and_cashback(self):
        cases = [
            (0, 1, "Гость", 0, "Свой в пачке", 300),
            (170, 1, "Гость", 0, "Свой в пачке", 130),
            (300, 2, "Свой в пачке", 3, "Райдер Банды", 1200),
            (1500, 3, "Райдер Банды", 5, "Горный Король", 3000),
            (4500, 4, "Горный Король", 7, "Легенда Abhaz Band", 5500),
            (10000, 5, "Легенда Abhaz Band", 10, None, 0),
            (25000, 5, "Легенда Abhaz Band", 10, None, 0),
        ]
        for xp, exp_lvl, exp_name, exp_cb, exp_next_name, exp_to_next in cases:
            with self.subTest(xp=xp):
                res = bot.compute_club_level(xp)
                self.assertEqual(res["current_level"]["level"], exp_lvl)
                self.assertEqual(res["current_level"]["name"], exp_name)
                self.assertEqual(res["current_level"]["cashback_pct"], exp_cb)
                self.assertEqual(res["xp_to_next"], exp_to_next)
                if exp_next_name is None:
                    self.assertIsNone(res["next_level"])
                    self.assertEqual(res["progress_pct"], 100)
                else:
                    self.assertEqual(res["next_level"]["name"], exp_next_name)

    def test_gear_table_7000_rub_awards_170_xp_and_unlocks_stage_1_without_duplicates(self):
        # Кейс: «Стол за 7 000 ₽» -> +70 XP база + 100 XP за «Первое улучшение» = 170 XP, прогресс 7 000 / 25 000 ₽
        res1 = bot.calculate_xp_award(None, "gear", 7000)
        self.assertEqual(res1["base_xp"], 70)
        self.assertEqual(res1["stage_bonus_xp"], 100)
        self.assertEqual(res1["total_xp_awarded"], 170)
        self.assertEqual(res1["new_total_xp"], 170)
        self.assertEqual(res1["new_progress"], 7000)
        self.assertEqual([s["title"] for s in res1["newly_unlocked_stages"]], ["Первое улучшение"])
        self.assertEqual(res1["new_state"]["unlocked_stages"]["gear"], [1])
        self.assertEqual(res1["next_stage"]["target"], 25000)
        self.assertEqual(res1["new_level"]["name"], "Гость")
        self.assertEqual(res1["xp_to_next"], 130)

        # Повторная покупка 3 000 ₽ -> ступень 1 НЕ выдаётся повторно, только +30 базовых XP
        res2 = bot.calculate_xp_award(res1["new_state"], "gear", 3000)
        self.assertEqual(res2["base_xp"], 30)
        self.assertEqual(res2["stage_bonus_xp"], 0)
        self.assertEqual(res2["total_xp_awarded"], 30)
        self.assertEqual(res2["new_total_xp"], 200)
        self.assertEqual(res2["new_progress"], 10000)
        self.assertEqual(res2["newly_unlocked_stages"], [])
        self.assertEqual(res2["new_state"]["unlocked_stages"]["gear"], [1])

    def test_gear_bike_200000_rub_jumps_across_multiple_stages_and_levels(self):
        # Покупка байка за 200 000 ₽ -> +2 000 база + ступени 1 (+100), 2 (+200), 3 (+350) = 2 650 XP
        res = bot.calculate_xp_award(None, "gear", 200000)
        self.assertEqual(res["base_xp"], 2000)
        self.assertEqual(res["stage_bonus_xp"], 650)
        self.assertEqual(res["total_xp_awarded"], 2650)
        self.assertEqual(res["new_total_xp"], 2650)
        self.assertEqual(res["new_state"]["unlocked_stages"]["gear"], [1, 2, 3])
        self.assertEqual(
            [s["title"] for s in res["newly_unlocked_stages"]],
            ["Первое улучшение", "Любитель апгрейда", "Фанат апгрейда"],
        )
        self.assertEqual(res["next_stage"]["target"], 250000)
        self.assertTrue(res["leveled_up"])
        self.assertEqual(res["new_level"]["name"], "Райдер Банды")
        self.assertEqual(res["new_level"]["cashback_pct"], 5)

    def test_non_gear_branches_base_xp_and_input_parser(self):
        expected_base = {
            "camps": (1500, 150),
            "weekends": (400, 100),
            "races": (500, 100),
            "merch": (100, 100),
            "community": (150, 100),
        }
        for bid, (exp_base, exp_st1) in expected_base.items():
            with self.subTest(branch=bid):
                res = bot.calculate_xp_award(None, bid, 1)
                self.assertEqual(res["base_xp"], exp_base)
                self.assertEqual(res["stage_bonus_xp"], exp_st1)
                self.assertEqual(res["total_xp_awarded"], exp_base + exp_st1)

        # Input parsing checks
        self.assertEqual(bot.parse_xp_value_and_reason("gear", "7000 Стол под ноутбук"), (7000, "Стол под ноутбук"))
        self.assertEqual(bot.parse_xp_value_and_reason("gear", "7 000 ₽ Стол"), (7000, "Стол"))
        self.assertEqual(bot.parse_xp_value_and_reason("gear", "просто текст"), (None, ""))
        self.assertEqual(bot.parse_xp_value_and_reason("camps", "Новогодний кемп 2027"), (1, "Новогодний кемп 2027"))
        self.assertEqual(bot.parse_xp_value_and_reason("merch", "2 Джерси + бибы"), (2, "Джерси + бибы"))

    async def test_missing_gamification_table_falls_back_silently_to_zero_xp_in_cabinet(self):
        class _MissingTableSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def get(self, url, headers=None, timeout=10):
                return _FakeHttpResp(
                    status=404,
                    text_data='{"code":"PGRST205","message":"Could not find the table \'public.user_gamification\' in the schema cache"}',
                )

        with mock.patch.object(bot, "SUPABASE_URL", "https://example.supabase.co"), \
             mock.patch.object(bot, "SUPABASE_SERVICE_KEY", "service-key"):
            raw = await bot.sb_get_user_gamification(_MissingTableSession(), self.RIDER["id"])
        self.assertIsNone(raw)

        # GET /api/cabinet returns clean 0 XP gamification block even without table
        init_data = _build_signed_init_data(self.TEST_TOKEN, self.RIDER)
        with mock.patch.object(bot, "BOT_TOKEN", self.TEST_TOKEN), \
             mock.patch.object(bot, "ClientSession", _DummySession), \
             mock.patch.object(bot, "sb_get_subscriber", mock.AsyncMock(return_value={"user_id": self.RIDER["id"], "first_name": "Иван"})), \
             mock.patch.object(bot, "supabase_list_user_slots_all", mock.AsyncMock(return_value=[])), \
             mock.patch.object(bot, "get_overrides_cached", mock.AsyncMock(return_value={"events": {}, "tracks": {}})), \
             mock.patch.object(bot, "sb_get_user_gamification", mock.AsyncMock(return_value=None)):
            status, body, headers = await self._call_get_cabinet({"X-Telegram-Init-Data": init_data})

        self.assertEqual(status, 200)
        for k, v in EXPECTED_CORS_HEADERS.items():
            self.assertEqual(headers.get(k), v)
        gam = body["gamification"]
        self.assertEqual(gam["total_xp"], 0)
        self.assertEqual(gam["current_level"]["name"], "Гость")
        self.assertEqual(gam["current_level"]["cashback_pct"], 0)
        self.assertEqual(gam["next_level"]["name"], "Свой в пачке")
        self.assertEqual(gam["xp_to_next"], 300)
        self.assertEqual(gam["branch_progress"], {})
        self.assertEqual(gam["unlocked_stages"], {})
        self.assertEqual(gam["special_badges"], [])

    async def test_panel_admin_xp_award_flow_saves_and_congratulates_participant(self):
        # Verify /panel includes 🏆 Начислить XP without breaking existing buttons
        panel_cbs = [btn["callback_data"] for row in bot.admin_panel_keyboard()["inline_keyboard"] for btn in row if "callback_data" in btn]
        self.assertIn("xp_home", panel_cbs)
        self.assertIn("sys_rb_ask", panel_cbs)
        self.assertIn("qe_home", panel_cbs)
        self.assertIn("ev_bc_start", panel_cbs)

        stored_gam = {}
        xp_log_rows = []

        async def fake_get_gam(_session, tid):
            return stored_gam.get(int(tid))

        async def fake_upsert_gam(session, telegram_id, total_xp, branch_progress, unlocked_stages, special_badges=None):
            row = {
                "telegram_id": int(telegram_id),
                "total_xp": int(total_xp),
                "branch_progress": dict(branch_progress),
                "unlocked_stages": dict(unlocked_stages),
                "special_badges": list(special_badges or []),
            }
            stored_gam[int(telegram_id)] = row
            return True, row, "OK"

        async def fake_insert_log(session, telegram_id, branch, delta_value, xp_awarded, reason=""):
            xp_log_rows.append({
                "telegram_id": int(telegram_id),
                "branch": branch,
                "delta_value": delta_value,
                "xp_awarded": xp_awarded,
                "reason": reason,
            })
            return True

        edit_mock = mock.AsyncMock()
        send_mock = mock.AsyncMock(return_value={"ok": True})
        tg_req_mock = mock.AsyncMock()

        with mock.patch.object(bot, "ADMIN_ID", 303365656), \
             mock.patch.object(bot, "edit_message", edit_mock), \
             mock.patch.object(bot, "send_message", send_mock), \
             mock.patch.object(bot, "tg_request", tg_req_mock), \
             mock.patch.object(bot.aggregator, "sb_get_riders_summary", mock.AsyncMock(return_value={"recent_riders": [{"user_id": self.RIDER["id"], "first_name": "Иван", "username": "band_rider"}]})), \
             mock.patch.object(bot.aggregator, "sb_search_riders", mock.AsyncMock(return_value=[{"user_id": self.RIDER["id"], "first_name": "Иван", "username": "band_rider"}])), \
             mock.patch.object(bot, "sb_get_subscriber", mock.AsyncMock(return_value={"user_id": self.RIDER["id"], "first_name": "Иван", "username": "band_rider"})), \
             mock.patch.object(bot, "sb_update_subscriber", mock.AsyncMock()), \
             mock.patch.object(bot, "sb_get_user_gamification", side_effect=fake_get_gam), \
             mock.patch.object(bot, "sb_upsert_user_gamification", side_effect=fake_upsert_gam), \
             mock.patch.object(bot, "sb_insert_user_xp_log", side_effect=fake_insert_log):
            # Non-admin denied
            self.assertFalse(await bot.handle_xp_admin_callback(_DummySession(), 1, 10, "cb0", 999, "xp_home"))

            # Step 1: open xp_home -> pick user via @username
            self.assertTrue(await bot.handle_xp_admin_callback(_DummySession(), 303365656, 10, "cb1", 303365656, "xp_home"))
            self.assertEqual(bot.PENDING_INPUT[303365656]["mode"], "xp_pick_user")
            pending_u = bot.PENDING_INPUT.pop(303365656)
            self.assertTrue(await bot.handle_xp_admin_text_input(_DummySession(), 303365656, 303365656, "@band_rider", pending_u))

            # Step 2: pick branch gear
            self.assertTrue(await bot.handle_xp_admin_callback(_DummySession(), 303365656, 10, "cb2", 303365656, f"xp_branch:{self.RIDER['id']}:gear"))
            self.assertEqual(bot.PENDING_INPUT[303365656]["mode"], "xp_enter_value")

            # Step 3: enter '7000 Стол под ноутбук для станка' -> preview
            pending_v = bot.PENDING_INPUT.pop(303365656)
            self.assertTrue(await bot.handle_xp_admin_text_input(_DummySession(), 303365656, 303365656, "7000 Стол под ноутбук для станка", pending_v))
            self.assertIn(303365656, bot.PENDING_XP_AWARD)
            preview_text = send_mock.call_args.args[2]
            self.assertIn("+170 XP", preview_text)
            self.assertIn("Первое улучшение", preview_text)

            # Step 4: confirm -> persists & congratulates user
            send_mock.reset_mock()
            self.assertTrue(await bot.handle_xp_admin_callback(_DummySession(), 303365656, 11, "cb3", 303365656, "xp_confirm"))

        self.assertEqual(stored_gam[self.RIDER["id"]]["total_xp"], 170)
        self.assertEqual(stored_gam[self.RIDER["id"]]["branch_progress"]["gear"], 7000)
        self.assertEqual(stored_gam[self.RIDER["id"]]["unlocked_stages"]["gear"], [1])
        self.assertEqual(len(xp_log_rows), 1)
        self.assertEqual(xp_log_rows[0]["xp_awarded"], 170)
        self.assertEqual(xp_log_rows[0]["reason"], "Стол под ноутбук для станка")

        # Verify participant received congratulatory message
        send_mock.assert_awaited_once()
        self.assertEqual(send_mock.call_args.args[1], self.RIDER["id"])
        congrats_text = send_mock.call_args.args[2]
        self.assertIn("+170 XP", congrats_text)
        self.assertIn("Первое улучшение", congrats_text)
        self.assertIn("130 XP", congrats_text)
        self.assertIn("Свой в пачке", congrats_text)
        self.assertIn("Abhaz Band", congrats_text)

    def test_sql_migration_and_js_config_integrity(self):
        sql_path = REPO_ROOT / "sql" / "gamification_migration.sql"
        self.assertTrue(sql_path.is_file(), "sql/gamification_migration.sql must exist")
        sql = sql_path.read_text(encoding="utf-8")
        self.assertIn("CREATE TABLE IF NOT EXISTS public.user_gamification", sql)
        self.assertIn("CREATE TABLE IF NOT EXISTS public.user_xp_log", sql)
        self.assertIn("special_badges", sql)
        self.assertIn("FOR SELECT", sql)

        data_js = (REPO_ROOT / "js" / "data.js").read_text(encoding="utf-8")
        self.assertIn("const CLUB_LEVELS", data_js)
        self.assertIn("const ACHIEVEMENT_BRANCHES", data_js)
        for lvl in bot.CLUB_LEVELS:
            self.assertIn(lvl["name"], data_js)
        for branch in bot.ACHIEVEMENT_BRANCHES:
            self.assertIn(f'id: "{branch["id"]}"', data_js)
            for st in branch["stages"]:
                self.assertIn(st["title"], data_js)


if __name__ == "__main__":
    unittest.main()
