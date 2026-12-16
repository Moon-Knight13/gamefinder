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

    scheduler.add_job(
        _session_confirm_send,
        "cron",
        hour=9,
        minute=0,
        args=[bot],
        id="session_confirm_send",
        replace_existing=True,
    )
    scheduler.add_job(
        _session_confirm_check,
        "cron",
        minute=30,
        args=[bot],
        id="session_confirm_check",
        replace_existing=True,
    )
    scheduler.add_job(
        _reschedule_poll_check,
        "cron",
        minute=45,
        args=[bot],
        id="reschedule_poll_check",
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
                if game.get("reminder_sent"):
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
                    await bot.db.execute(
                        "UPDATE games SET reminder_sent = 1 WHERE id = ? AND guild_id = ?",
                        (game["id"], guild.id),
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
                if game.get("day_ping_sent"):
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
                await bot.db.execute(
                    "UPDATE games SET day_ping_sent = 1 WHERE id = ? AND guild_id = ?",
                    (game["id"], guild.id),
                )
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


async def _session_confirm_send(bot: GameFinder) -> None:
    """DM roster members for sessions at lead_time. Daily job."""
    import discord

    from bot.cogs.autopilot import SessionConfirmView
    from bot.db import queries

    for guild in bot.guilds:
        try:
            if not await queries.is_feature_enabled(bot.db, guild.id, "session_autopilot"):
                continue

            campaigns = await bot.db.fetch_all(
                "SELECT * FROM campaigns"
                " WHERE guild_id = ? AND auto_confirm = 1"
                " AND status = 'active'",
                (guild.id,),
            )

            for campaign in campaigns:
                remaining = campaign["session_count"] - campaign["sessions_completed"]
                if remaining <= 0:
                    continue

                next_num = campaign["sessions_completed"] + 1
                from bot.cogs.campaigns import _session_dates

                future_dates = _session_dates(
                    datetime.date.today(),
                    campaign["day_of_week"],
                    campaign["cadence"],
                    2,
                )
                if not future_dates:
                    continue
                next_date = future_dates[0]

                lead_target = datetime.date.today() + datetime.timedelta(
                    days=campaign["lead_time_days"]
                )

                if next_date > lead_target:
                    continue

                sid = await queries.create_session_row(
                    bot.db, campaign["id"], next_num, next_date.isoformat()
                )

                active_poll = await queries.get_active_poll_for_session(
                    bot.db, sid, guild.id
                )
                if active_poll:
                    continue

                existing = await queries.get_session_confirmations(bot.db, sid)
                notified_ids = {c["user_id"] for c in existing}

                roster = await queries.get_roster(bot.db, guild.id, campaign["id"])
                active = [
                    r
                    for r in roster
                    if r["status"] == "active" and r["user_id"] not in notified_ids
                ]
                if not active:
                    continue

                config = await queries.get_guild_config(bot.db, guild.id)
                if not config:
                    continue

                from bot.utils.formatting import make_block_config
                from bot.utils.time_blocks import block_to_utc_range

                bc = make_block_config(config)
                start_dt, end_dt = block_to_utc_range(
                    next_date, campaign["block"], config["timezone"], bc
                )

                for member_row in active:
                    member = guild.get_member(member_row["user_id"])
                    if not member:
                        try:
                            member = await guild.fetch_member(member_row["user_id"])
                        except Exception:
                            log.debug(
                                "Cannot resolve member %d",
                                member_row["user_id"],
                            )
                            continue
                    try:
                        embed = discord.Embed(
                            title=f"Session {next_num} — {campaign['title']}",
                            description=(
                                f"**{next_date.strftime('%A %d %b')}**, "
                                f"{campaign['block'].capitalize()}\n\n"
                                "Can you make it?"
                            ),
                            color=0x5865F2,
                        )
                        embed.set_footer(text=f"Session #{sid}")
                        view = SessionConfirmView(bot.db)
                        await member.send(embed=embed, view=view)
                        await queries.create_confirmation(bot.db, sid, member_row["user_id"])
                    except discord.HTTPException:
                        log.debug(
                            "Could not DM user %d for session %d",
                            member_row["user_id"],
                            sid,
                        )
        except Exception:
            log.exception("Session confirm send failed for guild %d", guild.id)


async def _advance_campaign_counter(
    db: object, campaign_id: int, guild_id: int
) -> None:
    """Increment sessions_completed so autopilot advances to the next session."""
    row = await db.fetch_one(
        "SELECT sessions_completed FROM campaigns"
        " WHERE id = ? AND guild_id = ?",
        (campaign_id, guild_id),
    )
    if row:
        await db.execute(
            "UPDATE campaigns SET sessions_completed = ?"
            " WHERE id = ? AND guild_id = ?",
            (row["sessions_completed"] + 1, campaign_id, guild_id),
        )


async def _session_confirm_check(bot: GameFinder) -> None:
    """Check cutoff-reached sessions for quorum. Hourly job."""
    import discord

    from bot.cogs.autopilot import RescheduleView
    from bot.db import queries

    for guild in bot.guilds:
        try:
            if not await queries.is_feature_enabled(bot.db, guild.id, "session_autopilot"):
                continue

            sessions = await queries.get_sessions_at_cutoff(bot.db, guild.id)

            config = await queries.get_guild_config(bot.db, guild.id)
            if not config:
                continue

            from bot.utils.formatting import make_block_config
            from bot.utils.time_blocks import block_to_utc_range

            bc = make_block_config(config)

            for sess in sessions:
                session_date = datetime.date.fromisoformat(sess["date"])
                block_start_utc, _ = block_to_utc_range(
                    session_date, sess["block"], config["timezone"], bc
                )
                cutoff_dt = block_start_utc - datetime.timedelta(hours=sess["rsvp_cutoff_hours"])

                now = datetime.datetime.now(datetime.UTC)
                if now < cutoff_dt:
                    continue

                confs = await queries.get_session_confirmations(bot.db, sess["session_id"])
                confirmed = sum(1 for c in confs if c["status"] == "confirmed")

                await bot.db.execute(
                    "UPDATE sessions SET evaluated = 1 WHERE id = ?",
                    (sess["session_id"],),
                )

                if confirmed >= sess["player_min"]:
                    await bot.db.execute(
                        "UPDATE sessions SET status = 'completed' WHERE id = ?",
                        (sess["session_id"],),
                    )
                    start_dt, end_dt = block_to_utc_range(
                        session_date,
                        sess["block"],
                        config["timezone"],
                        bc,
                    )
                    now_utc = datetime.datetime.now(datetime.UTC)
                    event_created = False
                    if start_dt > now_utc:
                        try:
                            await guild.create_scheduled_event(
                                name=(f"{sess['title']} #{sess['session_number']}"),
                                description=("Session confirmed via autopilot"),
                                start_time=start_dt,
                                end_time=end_dt,
                                entity_type=discord.EntityType.external,
                                privacy_level=(discord.PrivacyLevel.guild_only),
                                location="Discord",
                            )
                            event_created = True
                        except Exception:
                            log.exception(
                                "Failed to create event for session %d",
                                sess["session_id"],
                            )
                    else:
                        log.info(
                            "Session %d start already passed, skipping event",
                            sess["session_id"],
                        )

                    creator = guild.get_member(sess["creator_id"])
                    if not creator:
                        try:
                            creator = await guild.fetch_member(sess["creator_id"])
                        except Exception:
                            creator = None
                    event_note = (
                        " Event created!" if event_created else " (no event — start time passed)"
                    )
                    if creator:
                        import contextlib

                        with contextlib.suppress(discord.HTTPException):
                            await creator.send(
                                f"Session **{sess['title']}** "
                                f"#{sess['session_number']} confirmed! "
                                f"{confirmed}/{sess['player_max']} "
                                f"attending.{event_note}"
                            )
                    await _advance_campaign_counter(
                        bot.db, sess["campaign_id"], guild.id
                    )
                    log.info(
                        "Session %d confirmed: %d/%d",
                        sess["session_id"],
                        confirmed,
                        sess["player_min"],
                    )
                else:
                    nearby_dates = []
                    base = session_date
                    for offset in range(-3, 4):
                        if offset == 0:
                            continue
                        d = base + datetime.timedelta(days=offset)
                        if d < datetime.date.today():
                            continue
                        nearby_dates.append(d.isoformat())

                    avail = await queries.get_roster_availability(
                        bot.db,
                        guild.id,
                        sess["campaign_id"],
                        nearby_dates,
                    )
                    alternatives = []
                    for date_str, users in sorted(avail.items()):
                        if len(users) >= sess["player_min"]:
                            alternatives.append(
                                {
                                    "date": date_str,
                                    "block": sess["block"],
                                    "count": len(users),
                                }
                            )

                    creator = guild.get_member(sess["creator_id"])
                    if not creator:
                        try:
                            creator = await guild.fetch_member(sess["creator_id"])
                        except Exception:
                            creator = None
                    if creator:
                        try:
                            embed = discord.Embed(
                                title=(f"Quorum not met — {sess['title']}"),
                                description=(
                                    f"Only **{confirmed}/{sess['player_min']}** "
                                    f"confirmed for {sess['date']}."
                                ),
                                color=0xF0A020,
                            )
                            if alternatives:
                                alt_lines = [
                                    f"**{a['date']}** {a['block'].capitalize()}"
                                    f" — {a['count']} available"
                                    for a in alternatives[:4]
                                ]
                                embed.add_field(
                                    name="Alternatives",
                                    value="\n".join(alt_lines),
                                    inline=False,
                                )
                            embed.set_footer(text=f"Session #{sess['session_id']}")
                            view = RescheduleView(
                                bot.db,
                                sess["session_id"],
                                alternatives[:4],
                            )
                            await creator.send(embed=embed, view=view)
                        except discord.HTTPException:
                            log.debug(
                                "Could not DM creator %d",
                                sess["creator_id"],
                            )
                    await bot.db.execute(
                        "UPDATE sessions SET status = 'cancelled' WHERE id = ?",
                        (sess["session_id"],),
                    )
                    await _advance_campaign_counter(
                        bot.db, sess["campaign_id"], guild.id
                    )
                    log.info(
                        "Session %d quorum not met: %d/%d, %d alternatives",
                        sess["session_id"],
                        confirmed,
                        sess["player_min"],
                        len(alternatives),
                    )
        except Exception:
            log.exception("Session confirm check failed for guild %d", guild.id)


async def _reschedule_poll_check(bot: GameFinder) -> None:
    """Check for expired reschedule polls. Hourly at :45."""
    from bot.cogs.reschedule import _send_results_to_dm
    from bot.db import queries

    for guild in bot.guilds:
        try:
            if not await queries.is_feature_enabled(
                bot.db, guild.id, "session_autopilot"
            ):
                continue

            expired = await queries.get_expired_polls(bot.db, guild.id)
            for poll in expired:
                await bot.db.execute(
                    "UPDATE reschedule_polls SET status = 'expired'"
                    " WHERE id = ? AND guild_id = ?",
                    (poll["id"], guild.id),
                )
                await _send_results_to_dm(bot.db, poll["id"], guild.id, bot)
                log.info(
                    "Reschedule poll %d expired for guild %d",
                    poll["id"],
                    guild.id,
                )
        except Exception:
            log.exception(
                "Reschedule poll check failed for guild %d", guild.id
            )
