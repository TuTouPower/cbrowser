"""t118 AC-002: Native CDP auth/session state has terminal cleanup and bounds.

Fixed engine evidence: the target Chromium 146 Fetch domain emits
``Fetch.requestPaused`` for an interception and ``Fetch.authRequired`` when
that interception carries an auth challenge; it has no request-finished
event. The tests below lock the event shapes already used by
``test_t113_native_cdp.py`` and additionally cover the bounded/TTL fallback
required for sequences where no terminal event follows.
"""

from __future__ import annotations

import asyncio
import json

from cbrowser.runtime_agent.native_cdp import NativeCdpContext


class FakeWs:
    def __init__(self, *, reuse_ids: bool = False) -> None:
        self.sent: list[dict] = []
        self._replies: asyncio.Queue[str] = asyncio.Queue()
        self.closed = False
        self._reuse_ids = reuse_ids
        self._target_seq = 0
        self._session_seq = 0

    async def send(self, text: str) -> None:
        msg = json.loads(text)
        self.sent.append(msg)
        method = msg["method"]
        result: dict = {}
        if method == "Target.getTargets":
            result = {"targetInfos": []}
        elif method == "Target.createTarget":
            self._target_seq += 1
            result = {"targetId": "t1" if self._reuse_ids else f"t{self._target_seq}"}
        elif method == "Target.attachToTarget":
            self._session_seq += 1
            result = {"sessionId": "s1" if self._reuse_ids else f"s{self._session_seq}"}
        elif method in (
            "Target.setAutoAttach",
            "Fetch.enable",
            "Runtime.enable",
            "Fetch.continueWithAuth",
            "Fetch.continueRequest",
            "Target.closeTarget",
            "Browser.close",
        ):
            result = {}
        await self._replies.put(json.dumps({"id": msg["id"], "result": result}))

    async def recv(self) -> str:
        return await self._replies.get()

    async def close(self) -> None:
        self.closed = True


async def _emit(
    ws: FakeWs,
    method: str,
    params: dict,
    *,
    session_id: str | None = None,
) -> None:
    payload: dict = {"method": method, "params": params}
    if session_id is not None:
        payload["sessionId"] = session_id
    await ws._replies.put(json.dumps(payload))


def _sent(ws: FakeWs, method: str) -> list[dict]:
    return [msg for msg in ws.sent if msg["method"] == method]


async def _wait_for(predicate, timeout: float = 3.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() >= deadline:
            raise AssertionError("condition was not reached before timeout")
        await asyncio.sleep(0.005)


async def test_t118_same_request_second_auth_cancels_without_revival() -> None:
    ws = FakeWs()
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        await ctx.new_page()

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-1"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 1)
        assert _sent(ws, "Fetch.continueWithAuth")[0]["params"][
            "authChallengeResponse"
        ] == {
            "response": "ProvideCredentials",
            "username": "alice",
            "password": "secret",
        }
        assert ("s1", "req-1") in ctx._auth_attempted

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-1"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 2)
        assert (
            _sent(ws, "Fetch.continueWithAuth")[1]["params"]["authChallengeResponse"][
                "response"
            ]
            == "CancelAuth"
        )
        assert ("s1", "req-1") not in ctx._auth_attempted
        assert ("s1", "req-1") in ctx._auth_cancelled

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-1"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 3)
        assert (
            _sent(ws, "Fetch.continueWithAuth")[2]["params"]["authChallengeResponse"][
                "response"
            ]
            == "CancelAuth"
        )
        assert ("s1", "req-1") not in ctx._auth_attempted
    finally:
        await ctx.close()


async def test_t118_request_paused_after_auth_is_terminal_and_blocks_late_auth() -> None:
    ws = FakeWs()
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        await ctx.new_page()

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-2"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 1)
        assert ("s1", "req-2") in ctx._auth_attempted

        await _emit(ws, "Fetch.requestPaused", {"requestId": "req-2"}, session_id="s1")
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueRequest")) == 1)
        assert ("s1", "req-2") not in ctx._auth_attempted
        assert ("s1", "req-2") in ctx._auth_cancelled

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-2"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 2)
        assert (
            _sent(ws, "Fetch.continueWithAuth")[1]["params"]["authChallengeResponse"][
                "response"
            ]
            == "CancelAuth"
        )
        assert ("s1", "req-2") not in ctx._auth_attempted
    finally:
        await ctx.close()


async def test_t118_fetch_event_order_paused_then_auth_keeps_proxy_auth() -> None:
    """Chromium 146 order evidence: requestPaused precedes authRequired."""
    ws = FakeWs()
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        await ctx.new_page()

        await _emit(ws, "Fetch.requestPaused", {"requestId": "req-3"}, session_id="s1")
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueRequest")) == 1)
        assert ("s1", "req-3") not in ctx._auth_attempted
        assert ("s1", "req-3") not in ctx._auth_cancelled

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-3"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 1)
        assert (
            _sent(ws, "Fetch.continueWithAuth")[0]["params"]["authChallengeResponse"][
                "response"
            ]
            == "ProvideCredentials"
        )
        assert ("s1", "req-3") in ctx._auth_attempted
    finally:
        await ctx.close()


async def test_t118_same_request_id_across_sessions_is_independent() -> None:
    ws = FakeWs()
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        await ctx.new_page()
        await ctx.new_page()

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "shared"}, session_id="s1"
        )
        await _emit(
            ws, "Fetch.authRequired", {"requestId": "shared"}, session_id="s2"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 2)
        responses = [
            msg["params"]["authChallengeResponse"]["response"]
            for msg in _sent(ws, "Fetch.continueWithAuth")
        ]
        assert responses == ["ProvideCredentials", "ProvideCredentials"]
        assert set(ctx._auth_attempted) == {
            ("s1", "shared"),
            ("s2", "shared"),
        }

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "shared"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 3)
        assert (
            _sent(ws, "Fetch.continueWithAuth")[2]["params"]["authChallengeResponse"][
                "response"
            ]
            == "CancelAuth"
        )
        assert ("s1", "shared") not in ctx._auth_attempted
        assert ("s2", "shared") in ctx._auth_attempted
    finally:
        await ctx.close()


async def test_t118_long_request_sequences_stay_bounded() -> None:
    ws = FakeWs()
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        await ctx.new_page()

        total = 1200
        for index in range(total):
            await _emit(
                ws,
                "Fetch.authRequired",
                {"requestId": f"req-{index}"},
                session_id="s1",
            )
        await _wait_for(
            lambda: len(_sent(ws, "Fetch.continueWithAuth")) == total, timeout=15.0
        )
        assert len(ctx._auth_attempted) <= 1024
        assert len(ctx._auth_attempted) < total

        for index in range(total):
            await _emit(
                ws,
                "Fetch.requestPaused",
                {"requestId": f"req-{index}"},
                session_id="s1",
            )
        await _wait_for(
            lambda: len(_sent(ws, "Fetch.continueRequest")) == total, timeout=15.0
        )
        assert ctx._auth_attempted == {}
        assert len(ctx._auth_cancelled) <= 256
    finally:
        await ctx.close()


async def test_t118_target_destroy_and_detach_clear_sessions_and_late_events() -> None:
    ws = FakeWs()
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        page_one = await ctx.new_page()
        page_two = await ctx.new_page()
        assert ctx._attached_sessions == {"s1", "s2"}

        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-a"}, session_id="s1"
        )
        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-b"}, session_id="s2"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 2)
        assert set(ctx._auth_attempted) == {("s1", "req-a"), ("s2", "req-b")}

        await _emit(ws, "Target.targetDestroyed", {"targetId": page_one._target})
        await _wait_for(lambda: "s1" not in ctx._attached_sessions)
        assert page_one not in ctx.pages
        assert "s2" in ctx._attached_sessions
        assert set(ctx._auth_attempted) == {("s2", "req-b")}
        assert ("s1", "req-a") not in ctx._auth_cancelled

        auth_count = len(_sent(ws, "Fetch.continueWithAuth"))
        await _emit(
            ws, "Fetch.authRequired", {"requestId": "req-a"}, session_id="s1"
        )
        await _emit(
            ws,
            "Target.attachedToTarget",
            {
                "sessionId": "s1",
                "targetInfo": {"targetId": page_one._target, "type": "page"},
            },
        )
        await asyncio.sleep(0.05)
        assert len(_sent(ws, "Fetch.continueWithAuth")) == auth_count
        assert "s1" not in ctx._attached_sessions
        assert ("s1", "req-a") not in ctx._auth_attempted
        assert ("s1", "req-a") not in ctx._auth_cancelled

        await _emit(ws, "Target.detachedFromTarget", {"sessionId": page_two._session})
        await _wait_for(lambda: "s2" not in ctx._attached_sessions)
        assert page_two not in ctx.pages
        assert ctx._auth_attempted == {}
        assert ctx._auth_cancelled == {}

        paused_count = len(_sent(ws, "Fetch.continueRequest"))
        await _emit(ws, "Fetch.requestPaused", {"requestId": "req-b"}, session_id="s2")
        await _emit(
            ws,
            "Target.attachedToTarget",
            {
                "sessionId": "s2",
                "targetInfo": {"targetId": page_two._target, "type": "page"},
            },
        )
        await asyncio.sleep(0.05)
        assert len(_sent(ws, "Fetch.continueRequest")) == paused_count
        assert "s2" not in ctx._attached_sessions
    finally:
        await ctx.close()


async def test_t118_explicit_reattach_after_destroy_allows_fake_id_reuse() -> None:
    ws = FakeWs(reuse_ids=True)
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        page = await ctx.new_page()
        await _emit(
            ws, "Fetch.authRequired", {"requestId": "first"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 1)
        await _emit(ws, "Target.targetDestroyed", {"targetId": page._target})
        await _wait_for(lambda: ctx.pages == [])

        await ctx.new_page()
        assert "s1" in ctx._attached_sessions
        await _emit(
            ws, "Fetch.authRequired", {"requestId": "second"}, session_id="s1"
        )
        await _wait_for(lambda: len(_sent(ws, "Fetch.continueWithAuth")) == 2)
        assert (
            _sent(ws, "Fetch.continueWithAuth")[1]["params"]["authChallengeResponse"][
                "response"
            ]
            == "ProvideCredentials"
        )
    finally:
        await ctx.close()


async def test_t118_repeated_page_open_close_does_not_grow_session_state() -> None:
    ws = FakeWs()
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        for index in range(30):
            page = await ctx.new_page()
            assert page._session in ctx._attached_sessions
            request_id = f"loop-{index}"
            await _emit(
                ws,
                "Fetch.authRequired",
                {"requestId": request_id},
                session_id=page._session,
            )
            await _wait_for(
                lambda: len(_sent(ws, "Fetch.continueWithAuth")) == index + 1
            )
            await page.close()
            assert page._session not in ctx._attached_sessions
            assert (page._session, request_id) not in ctx._auth_attempted
            assert (page._session, request_id) not in ctx._auth_cancelled
            assert ctx._attached_sessions == set()
            assert ctx.pages == []
    finally:
        await ctx.close()
