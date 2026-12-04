"""E2E tests for /tags seed, list, add, remove, rename with input guards."""

import pytest

from bot.cogs.tags import tags_add, tags_list, tags_remove, tags_rename, tags_seed
from bot.db import queries
from tests.mock_discord import MockChoice

GUILD = 500
ADMIN = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(ADMIN)
    return harness


async def test_tags_seed_returns_picker_view(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_seed.callback(inter)
    assert inter.response.last_send.get("view") is not None
    assert inter.response.last_send.get("ephemeral") is True


async def test_tags_list_empty(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_list.callback(inter)
    assert "No tags" in inter.response.last_send["content"]


async def test_tags_add_input_guard_resolves(ready):
    await queries.create_tag(ready.db, GUILD, "system", "D&D 5e", ADMIN)
    inter = ready.interaction(GUILD, ADMIN)
    await tags_add.callback(inter, category=MockChoice("System", "system"), name="dnd")
    content = inter.response.last_send["content"]
    assert "D&D 5e" in content


async def test_tags_add_novel_tag(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_add.callback(
        inter, category=MockChoice("System", "system"), name="My Custom System"
    )
    assert "My Custom System" in inter.response.last_send["content"]
    tags = await queries.get_tags(ready.db, GUILD, "system")
    assert any(t["name"] == "My Custom System" for t in tags)


async def test_tags_add_empty_name_rejected(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_add.callback(inter, category=MockChoice("System", "system"), name="")
    assert "empty" in inter.response.last_send["content"].lower()


async def test_tags_remove_cascades(ready):
    tid = await queries.create_tag(ready.db, GUILD, "system", "Test System", ADMIN)
    await queries.set_player_tags(ready.db, GUILD, ADMIN, [tid])
    inter = ready.interaction(GUILD, ADMIN)
    await tags_remove.callback(inter, tag_id=tid)
    assert "Removed" in inter.response.last_send["content"]
    tags = await queries.get_tags(ready.db, GUILD, "system")
    assert len(tags) == 0
    ptags = await queries.get_player_tags(ready.db, GUILD, ADMIN)
    assert len(ptags) == 0


async def test_tags_remove_not_found(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_remove.callback(inter, tag_id=99999)
    assert "not found" in inter.response.last_send["content"].lower()


async def test_tags_rename_with_guard(ready):
    tid = await queries.create_tag(ready.db, GUILD, "system", "placeholder", ADMIN)
    inter = ready.interaction(GUILD, ADMIN)
    await tags_rename.callback(inter, tag_id=tid, name="dnd 5e")
    content = inter.response.last_send["content"]
    assert "D&D 5e" in content
    tags = await queries.get_tags(ready.db, GUILD, "system")
    assert tags[0]["name"] == "D&D 5e"


async def test_tags_rename_empty_rejected(ready):
    tid = await queries.create_tag(ready.db, GUILD, "system", "Test", ADMIN)
    inter = ready.interaction(GUILD, ADMIN)
    await tags_rename.callback(inter, tag_id=tid, name="  ")
    assert "empty" in inter.response.last_send["content"].lower()


async def test_tags_list_grouped(ready):
    await queries.create_tag(ready.db, GUILD, "system", "D&D 5e", ADMIN)
    await queries.create_tag(ready.db, GUILD, "tone", "Heroic", ADMIN)
    await queries.create_tag(ready.db, GUILD, "setting", "High Fantasy", ADMIN)
    inter = ready.interaction(GUILD, ADMIN)
    await tags_list.callback(inter)
    content = inter.response.last_send["content"]
    assert "D&D 5e" in content
    assert "Heroic" in content
    assert "High Fantasy" in content


async def test_tags_guild_isolation(ready):
    other_guild = 999
    await ready.setup_guild(other_guild)
    await queries.create_tag(ready.db, GUILD, "system", "D&D 5e", ADMIN)
    inter = ready.interaction(other_guild, ADMIN)
    await tags_list.callback(inter)
    assert "No tags" in inter.response.last_send["content"]
