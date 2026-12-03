import base64
import json
import unittest
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx

from software_factory.providers.codex_auth import CLIENT_ID
from software_factory.providers.signin import SignInState, SignInUnavailable
from software_factory.providers.signin_codex import (
    CODEX_FLOW_TTL,
    DEVICE_REDIRECT_URI,
    DEVICE_TOKEN_URL,
    DEVICE_USERCODE_URL,
    DEVICE_VERIFY_URL,
    CodexDeviceSignIn,
    build_auth_json,
)

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
TOKEN_URL = "https://auth.openai.com/oauth/token"


def jwt(claims: dict) -> str:
    part = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"h.{part}.s"


ID_TOKEN = jwt({"https://api.openai.com/auth": {"chatgpt_account_id": "acc-1"}})
SECRET_DEVICE_ID = "dev-auth-secret"


class Recorder:
    def __init__(self, *responses):
        self.requests: list[httpx.Request] = []
        self._responses = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


def started(interval="5"):
    return httpx.Response(
        200, json={"device_auth_id": SECRET_DEVICE_ID, "user_code": "ABCD-1234", "interval": interval}
    )


async def start_flow(interval="5"):
    rec = Recorder(started(interval))
    flow = await CodexDeviceSignIn.start(rec.client(), NOW)
    return flow, rec


class CodexSignInTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_returns_code_and_interval(self):
        flow, rec = await start_flow("5")
        self.assertEqual(flow.user_code, "ABCD-1234")
        self.assertEqual(flow.interval, 5)
        self.assertEqual(flow.expires_at, NOW + CODEX_FLOW_TTL)
        self.assertEqual(str(rec.requests[0].url), DEVICE_USERCODE_URL)
        self.assertEqual(json.loads(rec.requests[0].content), {"client_id": CLIENT_ID})
        self.assertEqual(
            flow.describe(),
            {
                "method": "device_code",
                "url": DEVICE_VERIFY_URL,
                "user_code": "ABCD-1234",
                "interval": 5,
                "expires_at": flow.expires_at.isoformat(),
            },
        )
        self.assertNotIn(SECRET_DEVICE_ID, repr(flow))

    async def test_start_accepts_number_alias_and_bad_interval(self):
        rec = Recorder(
            httpx.Response(200, json={"device_auth_id": "d", "usercode": "X", "interval": 7}),
            httpx.Response(200, json={"device_auth_id": "d", "user_code": "X", "interval": "abc"}),
        )
        client = rec.client()
        self.assertEqual((await CodexDeviceSignIn.start(client, NOW)).interval, 7)
        self.assertEqual((await CodexDeviceSignIn.start(client, NOW)).interval, 5)

    async def test_start_unavailable(self):
        for item in (
            httpx.Response(500),
            httpx.Response(429),
            httpx.Response(404),
            httpx.Response(200, json={"user_code": "X"}),
            httpx.Response(200, text="not json"),
            httpx.ConnectError("boom dev-auth-secret"),
        ):
            with self.assertRaises(SignInUnavailable) as ctx:
                await CodexDeviceSignIn.start(Recorder(item).client(), NOW)
            self.assertNotIn("secret", str(ctx.exception))

    async def test_start_404_says_device_code_disabled(self):
        with self.assertRaises(SignInUnavailable) as ctx:
            await CodexDeviceSignIn.start(Recorder(httpx.Response(404, text="corpo-secreto")).client(), NOW)
        self.assertIn("não habilitado", str(ctx.exception))
        self.assertNotIn("corpo-secreto", str(ctx.exception))

    async def test_poll_pending(self):
        flow, _ = await start_flow()
        rec = Recorder(httpx.Response(403))
        result = await flow.poll(rec.client(), NOW)
        self.assertEqual(result.state, SignInState.PENDING)
        self.assertEqual(str(rec.requests[0].url), DEVICE_TOKEN_URL)
        self.assertEqual(
            json.loads(rec.requests[0].content),
            {"device_auth_id": SECRET_DEVICE_ID, "user_code": "ABCD-1234"},
        )

    async def test_poll_404_pending(self):
        flow, _ = await start_flow()
        result = await flow.poll(Recorder(httpx.Response(404)).client(), NOW)
        self.assertEqual(result.state, SignInState.PENDING)

    async def test_poll_before_interval_does_not_call(self):
        flow, _ = await start_flow("5")
        rec = Recorder(httpx.Response(403))
        client = rec.client()
        await flow.poll(client, NOW)
        result = await flow.poll(client, NOW + timedelta(seconds=2))
        self.assertEqual(result.state, SignInState.PENDING)
        self.assertEqual(len(rec.requests), 1)

    async def test_poll_after_interval_calls_again(self):
        flow, _ = await start_flow("5")
        rec = Recorder(httpx.Response(403), httpx.Response(403))
        client = rec.client()
        await flow.poll(client, NOW)
        await flow.poll(client, NOW + timedelta(seconds=5))
        self.assertEqual(len(rec.requests), 2)

    async def test_poll_denied(self):
        flow, _ = await start_flow()
        rec = Recorder(httpx.Response(400, json={"error": "access_denied", "x": "dev-auth-secret"}))
        result = await flow.poll(rec.client(), NOW)
        self.assertEqual(result.state, SignInState.DENIED)

    async def test_poll_expired_by_body(self):
        flow, _ = await start_flow()
        rec = Recorder(httpx.Response(400, json={"error": "expired_token"}))
        result = await flow.poll(rec.client(), NOW)
        self.assertEqual(result.state, SignInState.EXPIRED)

    async def test_poll_other_4xx_failed(self):
        flow, _ = await start_flow()
        rec = Recorder(httpx.Response(400, json={"error": "weird", "detail": "dev-auth-secret"}))
        result = await flow.poll(rec.client(), NOW)
        self.assertEqual(result.state, SignInState.FAILED)
        self.assertEqual(result.message, "HTTP 400")

    async def test_poll_expired_without_call(self):
        flow, _ = await start_flow()
        rec = Recorder()
        result = await flow.poll(rec.client(), flow.expires_at)
        self.assertEqual(result.state, SignInState.EXPIRED)
        self.assertEqual(rec.requests, [])

    async def test_poll_network_error_stays_pending(self):
        flow, _ = await start_flow()
        for item in (httpx.ConnectError("x"), httpx.Response(503), httpx.Response(429)):
            flow._last_poll = None
            result = await flow.poll(Recorder(item).client(), NOW)
            self.assertEqual(result.state, SignInState.PENDING)
            self.assertEqual(result.message, "OpenAI indisponível, tentando de novo")

    async def test_poll_approved_builds_auth_json(self):
        flow, _ = await start_flow()
        rec = Recorder(
            httpx.Response(
                200,
                json={"authorization_code": "authcode-1", "code_challenge": "c", "code_verifier": "ver-1"},
            ),
            httpx.Response(
                200,
                json={"id_token": ID_TOKEN, "access_token": "at-1", "refresh_token": "rt-1"},
            ),
        )
        result = await flow.poll(rec.client(), NOW)
        self.assertEqual(result.state, SignInState.CONNECTED)
        self.assertIsNone(result.expires_at)
        auth = json.loads(result.credential)
        self.assertEqual(auth["tokens"]["account_id"], "acc-1")
        self.assertEqual(auth["tokens"]["refresh_token"], "rt-1")
        self.assertEqual(auth["auth_mode"], "chatgpt")
        self.assertIsNone(auth["OPENAI_API_KEY"])
        self.assertTrue(auth["last_refresh"].endswith("Z"))
        self.assertNotIn("rt-1", repr(result))
        exchange = rec.requests[1]
        self.assertEqual(str(exchange.url), TOKEN_URL)
        self.assertEqual(exchange.headers["content-type"], "application/x-www-form-urlencoded")
        form = parse_qs(exchange.content.decode())
        self.assertEqual(form["grant_type"], ["authorization_code"])
        self.assertEqual(form["code"], ["authcode-1"])
        self.assertEqual(form["redirect_uri"], [DEVICE_REDIRECT_URI])
        self.assertEqual(form["client_id"], [CLIENT_ID])
        self.assertEqual(form["code_verifier"], ["ver-1"])

    async def test_exchange_refused_is_failed(self):
        flow, _ = await start_flow()
        rec = Recorder(
            httpx.Response(200, json={"authorization_code": "authcode-1", "code_verifier": "v"}),
            httpx.Response(400, json={"error": "invalid_grant", "detail": "authcode-1"}),
        )
        result = await flow.poll(rec.client(), NOW)
        self.assertEqual(result.state, SignInState.FAILED)
        self.assertEqual(result.message, "HTTP 400")

    async def test_exchange_network_error_and_invalid_auth_failed(self):
        flow, _ = await start_flow()
        ok = httpx.Response(200, json={"authorization_code": "c", "code_verifier": "v"})
        result = await flow.poll(Recorder(ok, httpx.ConnectError("x")).client(), NOW)
        self.assertEqual(result.state, SignInState.FAILED)
        flow._last_poll = None
        no_refresh = httpx.Response(200, json={"id_token": ID_TOKEN, "access_token": "a"})
        result = await flow.poll(Recorder(ok, no_refresh).client(), NOW)
        self.assertEqual(result.state, SignInState.FAILED)

    async def test_results_never_carry_secrets(self):
        flow, _ = await start_flow()
        secrets_ = (SECRET_DEVICE_ID, "authcode-1", "ver-1", "at-1", "rt-1")
        for item in (httpx.ConnectError("authcode-1"), httpx.Response(400, text="authcode-1 ver-1")):
            flow._last_poll = None
            result = await flow.poll(Recorder(item).client(), NOW)
            for s in secrets_:
                self.assertNotIn(s, repr(result))
                self.assertNotIn(s, result.message or "")


class BuildAuthJsonTests(unittest.TestCase):
    def test_omits_account_id_when_absent(self):
        text = build_auth_json(
            {"id_token": jwt({}), "access_token": "a", "refresh_token": "r"}, NOW
        )
        tokens = json.loads(text)["tokens"]
        self.assertNotIn("account_id", tokens)
        self.assertEqual(json.loads(text)["last_refresh"], "2026-12-03T12:00:00Z")


if __name__ == "__main__":
    unittest.main()
