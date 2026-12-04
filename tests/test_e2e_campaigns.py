"""E2E tests for /campaign-create, /campaigns, /campaign-status, /campaign-pause."""

import pytest

from bot.db import queries
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(USER)
    return harness


async def _create_campaign(harness, guild=GUILD, user=USER):
    inter = harness.interaction(guild, user)
    await harness.campaigns.campaign_create.callback(
        harness.campaigns,
        inter,
        title="Strahd",
        description="Gothic horror",
        day=MockChoice("Friday", 4),
        block=MockChoice("Evening", "evening"),
        sessions=8,
    )
    return inter


async def test_campaign_create(ready):
    inter = await _create_campaign(ready)
    assert inter.response.deferred is True
    campaigns = await queries.list_campaigns(ready.db, GUILD)
    assert len(campaigns) == 1
    assert campaigns[0]["title"] == "Strahd"


async def test_campaign_create_bad_sessions(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_create.callback(
        ready.campaigns,
        inter,
        title="Bad",
        description="X",
        day=MockChoice("Friday", 4),
        block=MockChoice("Evening", "evening"),
        sessions=99,
    )
    assert "1-" in inter.response.last_send["content"]


async def test_campaign_create_bad_player_range(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_create.callback(
        ready.campaigns,
        inter,
        title="Bad",
        description="X",
        day=MockChoice("Friday", 4),
        block=MockChoice("Evening", "evening"),
        sessions=8,
        player_min=10,
        player_max=5,
    )
    assert "Invalid" in inter.response.last_send["content"]


async def test_campaigns_list(ready):
    await _create_campaign(ready)
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaigns_list.callback(ready.campaigns, inter)
    assert "Strahd" in inter.response.last_send["content"]


async def test_campaigns_list_empty(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaigns_list.callback(ready.campaigns, inter)
    assert "No active" in inter.response.last_send["content"]


async def test_campaign_status(ready):
    await _create_campaign(ready)
    campaigns = await queries.list_campaigns(ready.db, GUILD)
    cid = campaigns[0]["id"]
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_status.callback(ready.campaigns, inter, campaign_id=cid)
    send = inter.response.last_send
    assert send.get("embed") is not None or "Strahd" in str(send)


async def test_campaign_status_not_found(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_status.callback(
        ready.campaigns, inter, campaign_id=99999
    )
    assert "not found" in inter.response.last_send["content"].lower()


async def test_campaign_pause(ready):
    await _create_campaign(ready)
    campaigns = await queries.list_campaigns(ready.db, GUILD)
    cid = campaigns[0]["id"]
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_pause.callback(ready.campaigns, inter, campaign_id=cid)
    content = inter.response.last_send["content"]
    assert "pause" in content.lower() or "resume" in content.lower()


async def test_campaigns_feature_gate(harness):
    guild = 504
    await harness.setup_guild(guild)
    await queries.set_feature(harness.db, guild, "campaigns", False)
    inter = harness.interaction(guild, USER)
    await harness.campaigns.campaigns_list.callback(harness.campaigns, inter)
    assert "disabled" in inter.response.last_send["content"].lower()
