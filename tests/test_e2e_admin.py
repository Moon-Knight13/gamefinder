"""E2E tests for /setup, /gf-config, /gf-prefs, /stats, /nudge, /data-delete."""

import pytest

from bot.cogs.settings import config_feature, config_show, prefs_set, prefs_show
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD, timezone="America/New_York")
    await harness.setup_user(USER)
    return harness


async def test_setup_configures_timezone(harness):
    inter = harness.interaction(GUILD, USER)
    await harness.admin.setup.callback(harness.admin, inter, timezone="Europe/London")
    assert "Europe/London" in inter.response.last_send["content"]


async def test_setup_rejects_bad_timezone(harness):
    inter = harness.interaction(GUILD, USER)
    await harness.admin.setup.callback(harness.admin, inter, timezone="Fake/Zone")
    assert "Unknown timezone" in inter.response.last_send["content"]


async def test_setup_rejects_bad_forecast(harness):
    inter = harness.interaction(GUILD, USER)
    await harness.admin.setup.callback(harness.admin, inter, forecast_weeks=99)
    assert "1-12" in inter.response.last_send["content"]


async def test_config_show(ready):
    inter = ready.interaction(GUILD, USER)
    await config_show.callback(inter)
    content = inter.response.last_send["content"]
    assert "Feature Toggles" in content
    assert "America/New_York" in content


async def test_config_feature_toggle(ready):
    inter = ready.interaction(GUILD, USER)
    await config_feature.callback(
        inter, name=MockChoice("games", "games"), toggle=MockChoice("on", "on")
    )
    assert "enabled" in inter.response.last_send["content"]


async def test_prefs_show(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_show.callback(inter)
    assert "DM Preferences" in inter.response.last_send["content"]


async def test_prefs_set_valid(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_player_cap", "default_player_cap"), value="6"
    )
    assert "Set **default_player_cap** to `6`" in inter.response.last_send["content"]


async def test_prefs_set_invalid_number(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_player_cap", "default_player_cap"), value="abc"
    )
    assert "must be a number" in inter.response.last_send["content"]


async def test_prefs_set_out_of_range(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_player_cap", "default_player_cap"), value="99"
    )
    assert "1-20" in inter.response.last_send["content"]


async def test_prefs_set_cadence_valid(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_cadence", "default_cadence"), value="biweekly"
    )
    assert "biweekly" in inter.response.last_send["content"]


async def test_prefs_set_cadence_invalid(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_cadence", "default_cadence"), value="monthly"
    )
    assert "weekly" in inter.response.last_send["content"]


async def test_stats_returns_embed(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.admin.stats.callback(ready.admin, inter)
    embed = inter.response.last_send.get("embed")
    assert embed is not None
    assert "Server Stats" in embed.title


async def test_nudge_posts_publicly(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.admin.nudge.callback(ready.admin, inter)
    content = inter.response.last_send["content"]
    assert "/available" in content
    assert inter.response.last_send.get("ephemeral") is not True


async def test_data_delete_shows_confirmation(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.admin.data_delete.callback(ready.admin, inter)
    assert "permanently delete" in inter.response.last_send["content"]
    assert inter.response.last_send.get("view") is not None
