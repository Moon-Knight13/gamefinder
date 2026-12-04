"""Tests for mock Discord objects used in E2E cog testing."""

import pytest

from tests.mock_discord import MockChannel, MockFollowup, MockMessage, MockResponse


async def test_response_captures_send_message():
    r = MockResponse()
    await r.send_message("hello", ephemeral=True)
    assert r.last_send["content"] == "hello"
    assert r.last_send["ephemeral"] is True
    assert r.is_done()


async def test_response_defer_then_followup():
    r = MockResponse()
    f = MockFollowup()
    await r.defer(ephemeral=True)
    assert r.deferred is True
    assert r.is_done()
    await f.send("result", ephemeral=True)
    assert f.sends[0]["content"] == "result"


async def test_followup_send_wait_returns_message():
    f = MockFollowup()
    msg = await f.send("x", wait=True)
    assert isinstance(msg, MockMessage)
    assert msg.id > 0


async def test_response_edit_message():
    r = MockResponse()
    await r.edit_message(content="updated")
    assert r.last_edit["content"] == "updated"


async def test_channel_send_returns_message():
    ch = MockChannel(123, "test")
    msg = await ch.send("hello")
    assert isinstance(msg, MockMessage)
    assert msg.channel == ch


async def test_channel_send_preserves_kwargs():
    ch = MockChannel(123, "test")
    msg = await ch.send("hi", embed="fake_embed", view="fake_view")
    assert msg.kwargs["content"] == "hi"
    assert msg.kwargs["embed"] == "fake_embed"
    assert msg.kwargs["view"] == "fake_view"


async def test_followup_send_wait_uses_channel():
    ch = MockChannel(777, "real-channel")
    f = MockFollowup(channel=ch)
    msg = await f.send("x", wait=True)
    assert msg.channel.id == 777


async def test_response_rejects_double_send():
    r = MockResponse()
    await r.send_message("first")
    with pytest.raises(RuntimeError, match="InteractionResponded"):
        await r.send_message("second")
