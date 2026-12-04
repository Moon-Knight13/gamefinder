"""E2E tests for /game-create, /games, /game-cancel, /game-edit."""

import datetime

import pytest

from bot.db import queries
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600
OTHER = 601


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(USER)
    await harness.setup_user(OTHER)
    return harness


def _future_date(days=3):
    return (datetime.date.today() + datetime.timedelta(days=days)).isoformat()


async def test_game_create_basic(ready):
    date = _future_date()
    inter = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter,
        title="Test Game",
        description="Fun times",
        date=date,
        block=MockChoice("Evening", "evening"),
        player_cap=5,
    )
    assert inter.response.deferred is True
    games = await queries.list_games(ready.db, GUILD)
    assert len(games) == 1
    assert games[0]["title"] == "Test Game"


async def test_game_create_invalid_date(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter,
        title="Bad",
        description="X",
        date="not-a-date",
        block=MockChoice("Evening", "evening"),
    )
    assert "YYYY-MM-DD" in inter.response.last_send["content"]


async def test_game_create_with_tag_guard(ready):
    await queries.create_tag(ready.db, GUILD, "system", "D&D 5e", USER)
    date = _future_date()
    inter = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter,
        title="DnD Night",
        description="Roll dice",
        date=date,
        block=MockChoice("Evening", "evening"),
        system="dnd",
    )
    games = await queries.list_games(ready.db, GUILD)
    game_tags = await queries.get_game_tags(ready.db, games[0]["id"], GUILD)
    tag_names = [t["name"] for t in game_tags]
    assert "D&D 5e" in tag_names


async def test_games_list_empty(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.games.games_list.callback(ready.games, inter)
    assert "No open games" in inter.response.last_send["content"]


async def test_games_list_with_games(ready):
    date = _future_date()
    inter1 = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter1,
        title="Listed Game",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    inter2 = ready.interaction(GUILD, USER)
    await ready.games.games_list.callback(ready.games, inter2)
    assert "Listed Game" in inter2.response.last_send["content"]


async def test_game_cancel_by_creator(ready):
    date = _future_date()
    inter1 = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter1,
        title="To Cancel",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    games = await queries.list_games(ready.db, GUILD)
    gid = games[0]["id"]
    inter2 = ready.interaction(GUILD, USER)
    await ready.games.game_cancel.callback(ready.games, inter2, game_id=gid)
    assert "cancelled" in inter2.response.last_send["content"].lower()
    game = await queries.get_game(ready.db, gid, GUILD)
    assert game["status"] == "cancelled"


async def test_game_cancel_by_non_creator(ready):
    date = _future_date()
    inter1 = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter1,
        title="Not Yours",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    games = await queries.list_games(ready.db, GUILD)
    gid = games[0]["id"]
    inter2 = ready.interaction(GUILD, OTHER)
    await ready.games.game_cancel.callback(ready.games, inter2, game_id=gid)
    assert "Only the creator" in inter2.response.last_send["content"]


async def test_game_cancel_not_found(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.games.game_cancel.callback(ready.games, inter, game_id=99999)
    assert "not found" in inter.response.last_send["content"].lower()


async def test_game_edit_by_creator(ready):
    date = _future_date()
    inter1 = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter1,
        title="Original",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    games = await queries.list_games(ready.db, GUILD)
    gid = games[0]["id"]
    inter2 = ready.interaction(GUILD, USER)
    await ready.games.game_edit.callback(
        ready.games, inter2, game_id=gid, title="Edited Title"
    )
    game = await queries.get_game(ready.db, gid, GUILD)
    assert game["title"] == "Edited Title"


async def test_game_edit_by_non_creator(ready):
    date = _future_date()
    inter1 = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter1,
        title="Not Yours",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    games = await queries.list_games(ready.db, GUILD)
    gid = games[0]["id"]
    inter2 = ready.interaction(GUILD, OTHER)
    await ready.games.game_edit.callback(ready.games, inter2, game_id=gid, title="Nope")
    assert "Only the creator" in inter2.response.last_send["content"]


async def test_games_feature_gate(harness):
    guild = 503
    await harness.setup_guild(guild)
    await queries.set_feature(harness.db, guild, "games", False)
    inter = harness.interaction(guild, USER)
    await harness.games.games_list.callback(harness.games, inter)
    assert "disabled" in inter.response.last_send["content"].lower()
