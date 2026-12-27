import hashlib
import hmac
import importlib
import json
import os
import pathlib
import sys
import time
import types
from typing import Optional
import unittest
import urllib.parse
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EXPECTED_CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, X-Telegram-Init-Data, Authorization",
}


def _install_minimal_aiohttp_stub():
    """Minimal aiohttp/aiohttp.web fallback so unit tests also run in stdlib-only environments."""
    aiohttp_mod = types.ModuleType("aiohttp")
    web_mod = types.ModuleType("aiohttp.web")

    class ClientSession:  # pragma: no cover - lightweight stub for stdlib-only test runs
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class HTTPException(Exception):
        def __init__(self, status=500, text="", headers=None):
            super().__init__(text)
            self.status = status
            self.text = text
            self.headers = dict(headers or {})

    class Response:
        def __init__(self, *, text="", body=None, status=200, headers=None, content_type="text/plain"):
            self.status = status
            self.headers = dict(headers or {})
            self.content_type = content_type
            if body is not None:
                self.body = body if isinstance(body, bytes) else str(body).encode("utf-8")
                self.text = self.body.decode("utf-8")
            else:
                self.text = text
                self.body = text.encode("utf-8")

    def json_response(data, *, status=200, headers=None):
        payload = json.dumps(data)
        merged = dict(headers or {})
        merged.setdefault("Content-Type", "application/json; charset=utf-8")
        return Response(text=payload, status=status, headers=merged, content_type="application/json")

    class Request:
        def __init__(self, method="GET", path="/", headers=None, body=None):
            self.method = method
            self.path = path
            self.headers = dict(headers or {})
            self._body = body

        async def json(self):
            if isinstance(self._body, (bytes, bytearray)):
                return json.loads(self._body.decode("utf-8"))
            if isinstance(self._body, str):
                return json.loads(self._body)
            if self._body is None:
                raise ValueError("Empty body")
            return self._body

    class _Router:
        def __init__(self):
            self.routes = []

        def add_get(self, path, handler):
            self.routes.append(("GET", path, handler))

        def add_post(self, path, handler):
            self.routes.append(("POST", path, handler))

        def add_options(self, path, handler):
            self.routes.append(("OPTIONS", path, handler))

    class Application(dict):
        def __init__(self, *, middlewares=()):
            super().__init__()
            self.middlewares = list(middlewares)
            self.router = _Router()
            self.on_startup = []
            self.on_cleanup = []

    def middleware(fn):
        return fn

    def run_app(*args, **kwargs):  # pragma: no cover
        pass

    web_mod.Application = Application
    web_mod.HTTPException = HTTPException
    web_mod.Request = Request
    web_mod.Response = Response
    web_mod.json_response = json_response
    web_mod.middleware = middleware
    web_mod.run_app = run_app

    aiohttp_mod.web = web_mod
    aiohttp_mod.ClientSession = ClientSession

    sys.modules["aiohttp"] = aiohttp_mod
    sys.modules["aiohttp.web"] = web_mod


try:
    import aiohttp  # noqa: F401
    from aiohttp import test_utils as aiohttp_test_utils
    HAS_REAL_AIOHTTP = True
except ModuleNotFoundError:
    _install_minimal_aiohttp_stub()
    aiohttp_test_utils = None
    HAS_REAL_AIOHTTP = False

bot = importlib.import_module("bot")


def _build_signed_init_data(
    bot_token: str,
    user: dict,
    *,
    auth_date: Optional[int] = None,
    query_id: str = "AAHdF6IQAAAAAN0XohDhrOrc",
) -> str:
    params = {
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "query_id": query_id,
        "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False),
    }
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    signature = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    params["hash"] = signature
    return urllib.parse.urlencode(params)


class TestTelegramWebAppInitDataValidation(unittest.TestCase):
    TEST_TOKEN = "123456789:TEST_BOT_TOKEN_FOR_UNIT_TESTS"

    def test_valid_init_data_signature_extracts_user_fields(self):
        init_data = _build_signed_init_data(
            self.TEST_TOKEN,
            {"id": 303365656, "username": "Piti4", "first_name": "George"},
        )
        result = bot.verify_telegram_webapp_init_data(init_data, bot_token=self.TEST_TOKEN)
        self.assertEqual(
            result,
            {
                "telegram_id": 303365656,
                "username": "Piti4",
                "first_name": "George",
            },
        )

    def test_valid_init_data_uses_token_from_env_when_module_token_empty(self):
        init_data = _build_signed_init_data(
            self.TEST_TOKEN,
            {"id": 777001, "username": "@rider_abhaz", "first_name": "Алексей"},
        )
        with mock.patch.object(bot, "BOT_TOKEN", ""), mock.patch.dict(
            os.environ, {"TELEGRAM_BOT_TOKEN": self.TEST_TOKEN}, clear=False
        ):
            result = bot.verify_telegram_webapp_init_data(init_data)
        self.assertEqual(
            result,
            {
                "telegram_id": 777001,
                "username": "rider_abhaz",
                "first_name": "Алексей",
            },
        )

    def test_corrupted_signature_is_rejected(self):
        init_data = _build_signed_init_data(
            self.TEST_TOKEN,
            {"id": 303365656, "username": "Piti4", "first_name": "George"},
        )
        # Flip last hex char of hash
        bad_last = "0" if init_data[-1] != "0" else "1"
        corrupted = init_data[:-1] + bad_last
        self.assertIsNone(bot.verify_telegram_webapp_init_data(corrupted, bot_token=self.TEST_TOKEN))

    def test_tampered_user_payload_is_rejected(self):
        init_data = _build_signed_init_data(
            self.TEST_TOKEN,
            {"id": 303365656, "username": "Piti4", "first_name": "George"},
        )
        tampered = init_data.replace("303365656", "999999999")
        self.assertIsNone(bot.verify_telegram_webapp_init_data(tampered, bot_token=self.TEST_TOKEN))

    def test_wrong_bot_token_is_rejected(self):
        init_data = _build_signed_init_data(
            self.TEST_TOKEN,
            {"id": 303365656, "username": "Piti4", "first_name": "George"},
        )
        self.assertIsNone(bot.verify_telegram_webapp_init_data(init_data, bot_token="999:OTHER_TOKEN"))

    def test_missing_or_empty_init_data_is_rejected(self):
        self.assertIsNone(bot.verify_telegram_webapp_init_data("", bot_token=self.TEST_TOKEN))
        self.assertIsNone(bot.verify_telegram_webapp_init_data("   ", bot_token=self.TEST_TOKEN))
        self.assertIsNone(bot.verify_telegram_webapp_init_data(None, bot_token=self.TEST_TOKEN))  # type: ignore[arg-type]
        self.assertIsNone(bot.verify_telegram_webapp_init_data("query_id=abc", bot_token=self.TEST_TOKEN))

    def test_missing_bot_token_is_rejected(self):
        init_data = _build_signed_init_data(
            self.TEST_TOKEN,
            {"id": 303365656, "username": "Piti4", "first_name": "George"},
        )
        with mock.patch.object(bot, "BOT_TOKEN", ""), mock.patch.dict(
            os.environ, {"TELEGRAM_BOT_TOKEN": ""}, clear=False
        ):
            self.assertIsNone(bot.verify_telegram_webapp_init_data(init_data))

    def test_expired_auth_date_is_rejected_by_default(self):
        old_ts = int(time.time()) - 200000
        init_data = _build_signed_init_data(
            self.TEST_TOKEN,
            {"id": 303365656, "username": "Piti4", "first_name": "George"},
            auth_date=old_ts,
        )
        self.assertIsNone(bot.verify_telegram_webapp_init_data(init_data, bot_token=self.TEST_TOKEN))
        self.assertIsNotNone(
            bot.verify_telegram_webapp_init_data(init_data, bot_token=self.TEST_TOKEN, max_age_sec=None)
        )

    def test_extract_webapp_init_data_headers(self):
        req_direct = types.SimpleNamespace(headers={"X-Telegram-Init-Data": "abc=1&hash=ff"})
        self.assertEqual(bot.extract_webapp_init_data(req_direct), "abc=1&hash=ff")

        req_tma = types.SimpleNamespace(headers={"Authorization": "tma abc=2&hash=ee"})
        self.assertEqual(bot.extract_webapp_init_data(req_tma), "abc=2&hash=ee")

        req_empty = types.SimpleNamespace(headers={})
        self.assertEqual(bot.extract_webapp_init_data(req_empty), "")


class TestApiHealthAndCors(unittest.IsolatedAsyncioTestCase):
    def _assert_cors_headers(self, headers):
        for name, expected_value in EXPECTED_CORS_HEADERS.items():
            self.assertEqual(headers.get(name), expected_value, f"Header mismatch for {name}")

    async def test_api_health_endpoint_returns_ok_and_cors_headers(self):
        if HAS_REAL_AIOHTTP:
            app = bot.create_web_app(include_lifecycle=False)
            async with aiohttp_test_utils.TestClient(aiohttp_test_utils.TestServer(app)) as client:
                resp = await client.get("/api/health")
                self.assertEqual(resp.status, 200)
                data = await resp.json()
                self.assertEqual(data, {"status": "ok", "service": "abhazband-app"})
                self._assert_cors_headers(resp.headers)
        else:
            req = types.SimpleNamespace(method="GET", path="/api/health", headers={})
            resp = await bot.api_cors_middleware(req, bot.api_health)
            self.assertEqual(resp.status, 200)
            self.assertEqual(json.loads(resp.text), {"status": "ok", "service": "abhazband-app"})
            self._assert_cors_headers(resp.headers)

    async def test_api_options_preflight_returns_204_and_cors_headers(self):
        if HAS_REAL_AIOHTTP:
            app = bot.create_web_app(include_lifecycle=False)
            async with aiohttp_test_utils.TestClient(aiohttp_test_utils.TestServer(app)) as client:
                for path in ("/api/health", "/api/kit-order", "/api/future-endpoint"):
                    with self.subTest(path=path):
                        resp = await client.options(path)
                        self.assertEqual(resp.status, 204)
                        self._assert_cors_headers(resp.headers)
        else:
            async def should_not_be_called(_request):
                self.fail("OPTIONS handler should return 204 directly from api_cors_middleware")

            for path in ("/api/health", "/api/kit-order", "/api/future-endpoint"):
                with self.subTest(path=path):
                    req = types.SimpleNamespace(method="OPTIONS", path=path, headers={})
                    resp = await bot.api_cors_middleware(req, should_not_be_called)
                    self.assertEqual(resp.status, 204)
                    self._assert_cors_headers(resp.headers)

    async def test_create_web_app_registers_middleware_and_routes(self):
        app = bot.create_web_app(include_lifecycle=False)
        self.assertIn(bot.api_cors_middleware, app.middlewares)
        if not HAS_REAL_AIOHTTP:
            registered = {(method, path) for method, path, _ in app.router.routes}
            self.assertIn(("GET", "/api/health"), registered)
            self.assertIn(("OPTIONS", "/api/health"), registered)
            self.assertIn(("OPTIONS", "/api/{tail:.*}"), registered)


if __name__ == "__main__":
    unittest.main()
