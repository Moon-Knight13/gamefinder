"""Tests verifying guild_id isolation on RSVP and roster queries.

Each test creates data in guild A and verifies guild B cannot access it.
"""

from bot.db import queries

GUILD_A = 1001
GUILD_B = 1002


async def _setup_guilds(db):
    await queries.ensure_guild(db, GUILD_A)
    await queries.ensure_guild(db, GUILD_B)
    await queries.ensure_user(db, 500)


async def _create_game(db, guild_id):
    return await queries.create_game(
        db,
        guild_id=guild_id,
        creator_id=500,
        title=f"Game in guild {guild_id}",
        description="",
        slot_date="2026-12-01",
        slot_block="evening",
        player_cap=5,
    )


async def _create_campaign(db, guild_id):
    return await queries.create_campaign(
        db,
        guild_id=guild_id,
        creator_id=500,
        title=f"Campaign in guild {guild_id}",
        description="",
        day_of_week=4,
        block="evening",
        session_count=8,
    )


# --- RSVP isolation ---


async def test_upsert_rsvp_wrong_guild_is_noop(db):
    await _setup_guilds(db)
    game_id = await _create_game(db, GUILD_A)
    await queries.upsert_rsvp(db, GUILD_B, game_id, 500, "going")
    counts = await queries.get_rsvp_counts(db, GUILD_A, game_id)
    assert counts.get("going", 0) == 0


async def test_get_rsvps_wrong_guild_returns_empty(db):
    await _setup_guilds(db)
    game_id = await _create_game(db, GUILD_A)
    await queries.upsert_rsvp(db, GUILD_A, game_id, 500, "going")
    rsvps = await queries.get_rsvps(db, GUILD_B, game_id)
    assert rsvps == []


async def test_get_rsvp_counts_wrong_guild_returns_empty(db):
    await _setup_guilds(db)
    game_id = await _create_game(db, GUILD_A)
    await queries.upsert_rsvp(db, GUILD_A, game_id, 500, "going")
    counts = await queries.get_rsvp_counts(db, GUILD_B, game_id)
    assert counts == {}


async def test_rsvp_correct_guild_works(db):
    await _setup_guilds(db)
    game_id = await _create_game(db, GUILD_A)
    await queries.upsert_rsvp(db, GUILD_A, game_id, 500, "going")
    counts = await queries.get_rsvp_counts(db, GUILD_A, game_id)
    assert counts["going"] == 1
    rsvps = await queries.get_rsvps(db, GUILD_A, game_id)
    assert len(rsvps) == 1


# --- Roster isolation ---


async def test_add_to_roster_wrong_guild_returns_false(db):
    await _setup_guilds(db)
    cid = await _create_campaign(db, GUILD_A)
    result = await queries.add_to_roster(db, GUILD_B, cid, 500)
    assert result is False
    roster = await queries.get_roster(db, GUILD_A, cid)
    assert len(roster) == 0


async def test_get_roster_wrong_guild_returns_empty(db):
    await _setup_guilds(db)
    cid = await _create_campaign(db, GUILD_A)
    await queries.add_to_roster(db, GUILD_A, cid, 500)
    roster = await queries.get_roster(db, GUILD_B, cid)
    assert roster == []


async def test_remove_from_roster_wrong_guild_is_noop(db):
    await _setup_guilds(db)
    cid = await _create_campaign(db, GUILD_A)
    await queries.add_to_roster(db, GUILD_A, cid, 500)
    await queries.remove_from_roster(db, GUILD_B, cid, 500)
    roster = await queries.get_roster(db, GUILD_A, cid)
    assert len(roster) == 1


async def test_roster_correct_guild_works(db):
    await _setup_guilds(db)
    cid = await _create_campaign(db, GUILD_A)
    assert await queries.add_to_roster(db, GUILD_A, cid, 500) is True
    roster = await queries.get_roster(db, GUILD_A, cid)
    assert len(roster) == 1
    await queries.remove_from_roster(db, GUILD_A, cid, 500)
    roster = await queries.get_roster(db, GUILD_A, cid)
    assert len(roster) == 0


# --- Cross-guild data leak regression ---


async def test_two_guilds_independent_rsvps(db):
    """RSVPs in guild A are invisible from guild B, and vice versa."""
    await _setup_guilds(db)
    game_a = await _create_game(db, GUILD_A)
    game_b = await _create_game(db, GUILD_B)
    await queries.upsert_rsvp(db, GUILD_A, game_a, 500, "going")
    await queries.upsert_rsvp(db, GUILD_B, game_b, 500, "maybe")

    counts_a = await queries.get_rsvp_counts(db, GUILD_A, game_a)
    counts_b = await queries.get_rsvp_counts(db, GUILD_B, game_b)
    assert counts_a == {"going": 1}
    assert counts_b == {"maybe": 1}

    assert await queries.get_rsvp_counts(db, GUILD_B, game_a) == {}
    assert await queries.get_rsvp_counts(db, GUILD_A, game_b) == {}


async def test_two_guilds_independent_rosters(db):
    """Roster in guild A is invisible from guild B."""
    await _setup_guilds(db)
    cid_a = await _create_campaign(db, GUILD_A)
    cid_b = await _create_campaign(db, GUILD_B)
    await queries.add_to_roster(db, GUILD_A, cid_a, 500)
    await queries.add_to_roster(db, GUILD_B, cid_b, 500)

    assert len(await queries.get_roster(db, GUILD_A, cid_a)) == 1
    assert len(await queries.get_roster(db, GUILD_B, cid_b)) == 1
    assert len(await queries.get_roster(db, GUILD_B, cid_a)) == 0
    assert len(await queries.get_roster(db, GUILD_A, cid_b)) == 0
