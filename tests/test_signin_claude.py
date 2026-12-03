import base64
import hashlib
import json
import unittest
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx

from software_factory.providers.signin import InvalidCode, SignInState, SignInUnavailable
from software_factory.providers.signin_claude import (
    CLAUDE_AUTHORIZE_URL,
    CLAUDE_CLIENT_ID,
    CLAUDE_FLOW_TTL,
    CLAUDE_REDIRECT_URI,
    CLAUDE_SCOPES,
    CLAUDE_TOKEN_TTL_S,
    ClaudeSignIn,
)

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _state(flow: ClaudeSignIn) -> str:
    return parse_qs(urlsplit(flow.url).query)["state"][0]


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


def ok(expires_in=31536000):
    body = {"access_token": "sk-ant-oat01-x"}
    if expires_in is not None:
        body["expires_in"] = expires_in
    return httpx.Response(200, json=body)


class ClaudeSignInTests(unittest.IsolatedAsyncioTestCase):
    def test_start_url_has_pkce_and_state(self):
        flow = ClaudeSignIn.start(NOW)
        parts = urlsplit(flow.url)
        self.assertEqual(f"{parts.scheme}://{parts.netloc}{parts.path}", CLAUDE_AUTHORIZE_URL)
        q = parse_qs(parts.query)
        self.assertEqual(q["code"], ["true"])
        self.assertEqual(q["client_id"], [CLAUDE_CLIENT_ID])
        self.assertEqual(q["response_type"], ["code"])
        self.assertEqual(q["redirect_uri"], [CLAUDE_REDIRECT_URI])
        self.assertEqual(q["scope"], [CLAUDE_SCOPES])
        self.assertEqual(q["code_challenge_method"], ["S256"])
        digest = hashlib.sha256(flow._verifier.encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        self.assertEqual(q["code_challenge"], [challenge])
        self.assertTrue(q["state"][0])
        self.assertEqual(flow.expires_at, NOW + CLAUDE_FLOW_TTL)

    def test_describe_has_no_secret(self):
        flow = ClaudeSignIn.start(NOW)
        data = flow.describe()
        self.assertEqual(
            data,
            {"method": "oauth_code", "url": flow.url, "expires_at": flow.expires_at.isoformat()},
        )
        self.assertEqual(flow.provider, "claude")
        self.assertEqual(flow.method, "oauth_code")
        text = json.dumps(data).replace(flow.url, "")
        self.assertNotIn(flow._verifier, text)
        self.assertNotIn(_state(flow), text)

    async def test_submit_code_exchanges_and_connects(self):
        flow = ClaudeSignIn.start(NOW)
        rec = Recorder(ok())
        async with rec.client() as http:
            result = await flow.submit_code(http, f"abc#{_state(flow)}", NOW)
        self.assertEqual(result.state, SignInState.CONNECTED)
        self.assertEqual(result.credential, "sk-ant-oat01-x")
        self.assertEqual(result.expires_at, NOW + timedelta(seconds=31536000))
        req = rec.requests[0]
        self.assertEqual(req.method, "POST")
        self.assertEqual(json.loads(req.content), {
            "grant_type": "authorization_code",
            "code": "abc",
            "state": _state(flow),
            "code_verifier": flow._verifier,
            "client_id": CLAUDE_CLIENT_ID,
            "redirect_uri": CLAUDE_REDIRECT_URI,
            "expires_in": CLAUDE_TOKEN_TTL_S,
        })

    async def test_missing_expires_in_uses_default_ttl(self):
        flow = ClaudeSignIn.start(NOW)
        rec = Recorder(ok(expires_in=None))
        async with rec.client() as http:
            result = await flow.submit_code(http, f"abc#{_state(flow)}", NOW)
        self.assertEqual(result.expires_at, NOW + timedelta(seconds=CLAUDE_TOKEN_TTL_S))

    async def test_absurd_expires_in_falls_back_to_default_ttl(self):
        for value in (10**15, 10**400, 2 * CLAUDE_TOKEN_TTL_S + 1):
            flow = ClaudeSignIn.start(NOW)
            rec = Recorder(ok(expires_in=value))
            async with rec.client() as http:
                result = await flow.submit_code(http, f"abc#{_state(flow)}", NOW)
            self.assertEqual(result.expires_at, NOW + timedelta(seconds=CLAUDE_TOKEN_TTL_S), value)

    async def test_pasted_code_is_stripped(self):
        flow = ClaudeSignIn.start(NOW)
        rec = Recorder(ok())
        async with rec.client() as http:
            await flow.submit_code(http, f"  abc#{_state(flow)}\n", NOW)
        self.assertEqual(json.loads(rec.requests[0].content)["code"], "abc")

    async def test_code_without_state_is_invalid(self):
        flow = ClaudeSignIn.start(NOW)
        rec = Recorder()
        async with rec.client() as http:
            for pasted in ("abc", "abc#", "#" + _state(flow), ""):
                with self.assertRaises(InvalidCode):
                    await flow.submit_code(http, pasted, NOW)
        self.assertEqual(rec.requests, [])

    async def test_wrong_state_is_invalid(self):
        flow = ClaudeSignIn.start(NOW)
        rec = Recorder()
        async with rec.client() as http:
            with self.assertRaises(InvalidCode):
                await flow.submit_code(http, "abc#outro", NOW)
        self.assertEqual(rec.requests, [])

    async def test_refused_code_is_invalid_and_retry_works(self):
        for status in (400, 401, 403):
            flow = ClaudeSignIn.start(NOW)
            rec = Recorder(httpx.Response(status, json={"error": "invalid_grant"}), ok())
            pasted = f"abc#{_state(flow)}"
            async with rec.client() as http:
                with self.assertRaises(InvalidCode):
                    await flow.submit_code(http, pasted, NOW)
                result = await flow.submit_code(http, pasted, NOW)
            self.assertEqual(result.state, SignInState.CONNECTED)

    async def test_server_error_is_unavailable(self):
        for outcome in (
            httpx.Response(500, text="boom"),
            httpx.Response(429),
            httpx.Response(404, text="nope"),
            httpx.ConnectError("down"),
            httpx.Response(200, json={"scope": "x"}),
        ):
            flow = ClaudeSignIn.start(NOW)
            rec = Recorder(outcome)
            async with rec.client() as http:
                with self.assertRaises(SignInUnavailable):
                    await flow.submit_code(http, f"abc#{_state(flow)}", NOW)

    async def test_errors_never_carry_secrets(self):
        outcomes = [
            httpx.Response(400, text="abc bad"),
            httpx.Response(500, text="abc"),
            httpx.ConnectError("abc"),
            httpx.Response(200, text="abc not json"),
        ]
        for outcome in outcomes:
            flow = ClaudeSignIn.start(NOW)
            state = _state(flow)
            rec = Recorder(outcome)
            async with rec.client() as http:
                with self.assertRaises((InvalidCode, SignInUnavailable)) as ctx:
                    await flow.submit_code(http, f"abc#{state}", NOW)
            text = str(ctx.exception)
            for secret in ("abc", state, flow._verifier):
                self.assertNotIn(secret, text)
        flow = ClaudeSignIn.start(NOW)
        with self.assertRaises(InvalidCode) as ctx:
            await flow.submit_code(None, "abc#outro", NOW)
        self.assertNotIn("abc", str(ctx.exception))
        self.assertNotIn("outro", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
