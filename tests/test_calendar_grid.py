import pytest

from bot.db import queries

GUILD = 1
USER = 100


@pytest.fixture
async def seeded(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER)
    return db


async def test_toggle_off_calendar_block_creates_suppressed(seeded):
    today = "2027-01-15"
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "morning", "calendar"
    )
    source = await queries.get_availability_source(
        seeded, GUILD, USER, today, "morning"
    )
    assert source == "calendar"
    await queries.delete_calendar_availability(
        seeded, GUILD, USER, today, "morning"
    )
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "morning", "suppressed"
    )
    source = await queries.get_availability_source(
        seeded, GUILD, USER, today, "morning"
    )
    assert source == "suppressed"


async def test_toggle_on_suppressed_becomes_manual(seeded):
    today = "2027-01-15"
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "evening", "suppressed"
    )
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "evening", "manual"
    )
    source = await queries.get_availability_source(
        seeded, GUILD, USER, today, "evening"
    )
    assert source == "manual"


async def test_delete_calendar_only(seeded):
    today = "2027-01-15"
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "morning", "manual"
    )
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "afternoon", "calendar"
    )
    await queries.delete_calendar_availability(
        seeded, GUILD, USER, today, "morning"
    )
    await queries.delete_calendar_availability(
        seeded, GUILD, USER, today, "afternoon"
    )
    morning = await queries.get_availability_source(
        seeded, GUILD, USER, today, "morning"
    )
    afternoon = await queries.get_availability_source(
        seeded, GUILD, USER, today, "afternoon"
    )
    assert morning == "manual"
    assert afternoon is None
