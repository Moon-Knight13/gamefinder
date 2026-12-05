"""Scheduled jobs: auto-purge stale availability, game reminders."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING

from apscheduler.schedulers.asyncio import AsyncIOScheduler

if TYPE_CHECKING:
    from bot.bot import GameFinder

log = logging.getLogger(__name__)


def setup_scheduler(bot: GameFinder) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()

    scheduler.add_job(
        _purge_stale_availability,
        "cron",
        hour=3,
        minute=0,
        args=[bot],
        id="purge_stale",
        replace_existing=True,
    )
    scheduler.add_job(
        _game_reminders,
        "cron",
        hour=9,
        minute=0,
        args=[bot],
        id="game_reminders",
        replace_existing=True,
    )
    scheduler.add_job(
        _game_day_pings,
        "cron",
        hour=10,
        minute=0,
        args=[bot],
        id="game_day_pings",
        replace_existing=True,
    )
    scheduler.add_job(
        _update_widgets,
        "interval",
        hours=1,
        args=[bot],
        id="update_widgets",
        replace_existing=True,
    )

    scheduler.add_job(
        _sync_calendars,
        "interval",
        hours=4,
        args=[bot],
        id="sync_calendars",
        replace_existing=True,
    )

    return scheduler


async def _purge_stale_availability(bot: GameFinder) -> None:
    """Remove availability entries older than each guild's forecast window."""
    from bot.db import queries

    for guild in bot.guilds:
        try:
            if not await queries.is_feature_enabled(bot.db, guild.id, "availability"):
                continue
            config = await queries.get_guild_config(bot.db, guild.id)
            if not config:
                continue
            cutoff = datetime.date.today() - datetime.timedelta(days=1)
            deleted = await queries.purge_stale_availability(bot.db, guild.id, cutoff.isoformat())
            if deleted > 0:
                log.info("Purged %d stale availability entries for guild %s", deleted, guild.name)
        except Exception:
            log.exception("Failed to purge stale availability for guild %d", guild.id)


async def _game_reminders(bot: GameFinder) -> None:
    """Send 24h prep reminder to game creators."""
    from bot.db import queries

    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

    for guild in bot.guilds:
        try:
            if not await queries.is_feature_enabled(bot.db, guild.id, "reminders"):
                continue
            games = await queries.list_games(bot.db, guild.id, status="open")
            full_games = await queries.list_games(bot.db, guild.id, status="full")
            all_games = games + full_games

            for game in all_games:
                if game["slot_date"] != tomorrow:
                    continue

                counts = await queries.get_rsvp_counts(bot.db, guild.id, game["id"])
                going = counts.get("going", 0)
                maybe = counts.get("maybe", 0)
                cant = counts.get("not_going", 0)

                try:
                    creator = guild.get_member(game["creator_id"])
                    if not creator:
                        creator = await guild.fetch_member(game["creator_id"])
                    await creator.send(
                        f"\U0001f4cb **Prep reminder: {game['title']}** is tomorrow!\n\n"
                        f"✅ Going: {going}  |  \U0001f914 Maybe: {maybe}  |  ❌ Can't: {cant}\n"
                        f"{'Enough players!' if going >= game['player_cap'] else 'Below cap.'}"
                    )
                    log.info("Sent prep reminder for game #%d to %s", game["id"], creator)
                except Exception:
                    log.debug("Could not DM creator of game #%d", game["id"])
        except Exception:
            log.exception("Failed to send reminders for guild %d", guild.id)


async def _game_day_pings(bot: GameFinder) -> None:
    """Post session-day ping in scheduling channel for today's games."""
    from bot.db import queries

    today = datetime.date.today().isoformat()

    for guild in bot.guilds:
        try:
            if not await queries.is_feature_enabled(bot.db, guild.id, "game_day_pings"):
                continue
            config = await queries.get_guild_config(bot.db, guild.id)
            if not config:
                continue

            channel = None
            if config["scheduling_channel_id"]:
                channel = guild.get_channel(config["scheduling_channel_id"])
            if not channel:
                continue

            games = await queries.list_games(bot.db, guild.id, status="open")
            full_games = await queries.list_games(bot.db, guild.id, status="full")
            all_games = games + full_games

            for game in all_games:
                if game["slot_date"] != today:
                    continue

                rsvps = await queries.get_rsvps(bot.db, guild.id, game["id"])
                going = [f"<@{r['user_id']}>" for r in rsvps if r["status"] == "going"]
                maybe = [f"<@{r['user_id']}>" for r in rsvps if r["status"] == "maybe"]

                parts = [f"\U0001f3b2 **{game['title']}** is today!"]
                if going:
                    parts.append(f"✅ Going: {' '.join(going[:15])}")
                if maybe:
                    parts.append(f"\U0001f914 Maybe — still in? {' '.join(maybe[:10])}")

                await channel.send("\n".join(parts))
                log.info("Posted day-of ping for game #%d", game["id"])
        except Exception:
            log.exception("Failed to send day pings for guild %d", guild.id)


async def _update_widgets(bot: GameFinder) -> None:
    """Update pinned stat widgets in all guilds."""
    import discord

    from bot.db import queries

    for guild in bot.guilds:
        try:
            if not await queries.is_feature_enabled(bot.db, guild.id, "widget"):
                continue
            config = await queries.get_guild_config(bot.db, guild.id)
            if not config or not config.get("widget_message_id"):
                continue

            channel = guild.get_channel(config["widget_channel_id"])
            if not channel:
                continue

            try:
                msg = await channel.fetch_message(config["widget_message_id"])
            except discord.NotFound:
                await queries.update_guild_config(
                    bot.db, guild.id, widget_message_id=None, widget_channel_id=None
                )
                continue

            admin_cog = bot.get_cog("AdminCog")
            if admin_cog:
                embed = await admin_cog._build_widget_embed(guild.id)
                await msg.edit(embed=embed)
                log.debug("Updated widget for guild %s", guild.name)
        except Exception:
            log.exception("Failed to update widget for guild %d", guild.id)


async def _sync_calendars(bot: GameFinder) -> None:
    """Fetch .ics URLs and sync availability for all subscribed users."""
    from bot.db import queries
    from bot.utils.calendar_sync import (
        CalendarFetchError,
        fetch_ics,
        sync_calendar,
    )
    from bot.utils.formatting import make_block_config

    subs = await queries.get_all_enabled_subscriptions(bot.db)
    if not subs:
        return

    log.info("Calendar sync: %d subscriptions", len(subs))

    for sub in subs:
        try:
            config = await queries.get_guild_config(bot.db, sub["guild_id"])
            if not config:
                continue

            ics_data = await fetch_ics(sub["url"])
            bc = make_block_config(config)
            forecast = config["forecast_weeks"] * 7

            result = await sync_calendar(
                bot.db,
                sub["guild_id"],
                sub["user_id"],
                ics_data,
                config["timezone"],
                bc,
                forecast_days=forecast,
            )

            now = datetime.datetime.now(datetime.UTC).isoformat()
            await queries.update_subscription_status(
                bot.db,
                sub["guild_id"],
                sub["user_id"],
                now,
                None,
            )
            log.info(
                "Synced calendar for user %d in guild %d: %d free, %d busy",
                sub["user_id"],
                sub["guild_id"],
                result.blocks_synced,
                result.blocks_busy,
            )
        except CalendarFetchError as e:
            await queries.update_subscription_status(
                bot.db,
                sub["guild_id"],
                sub["user_id"],
                sub.get("last_sync"),
                str(e),
            )
            log.warning(
                "Calendar fetch failed for user %d: %s",
                sub["user_id"],
                e,
            )
        except Exception:
            log.exception(
                "Calendar sync failed for user %d in guild %d",
                sub["user_id"],
                sub["guild_id"],
            )
