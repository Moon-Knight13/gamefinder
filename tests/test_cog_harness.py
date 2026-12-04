"""Tests for CogHarness — verifies all cogs load and basic command flow works."""

import pytest

from tests.cog_harness import CogHarness


@pytest.fixture
async def harness(db):
    return await CogHarness.create(db)


async def test_harness_has_all_cogs(harness):
    assert harness.admin is not None
    assert harness.games is not None
    assert harness.campaigns is not None
    assert harness.windows is not None
    assert harness.tags is not None
    assert harness.calendar is not None
    assert harness.settings is not None
    assert harness.availability is not None


async def test_harness_setup_command(harness):
    guild_id = 100
    inter = harness.interaction(guild_id, user_id=200)
    await harness.admin.setup.callback(harness.admin, inter, timezone="UTC")
    assert "UTC" in inter.response.last_send["content"]
    config = await harness.db.fetch_one(
        "SELECT timezone FROM guilds WHERE guild_id = ?", (guild_id,)
    )
    assert config["timezone"] == "UTC"
