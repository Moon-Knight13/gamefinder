from __future__ import annotations

import contextlib
import datetime
import logging
from typing import TYPE_CHECKING
from zoneinfo import available_timezones

import discord
from discord import app_commands
from discord.ext import commands

from bot.cogs.settings import require_feature
from bot.db import queries
from bot.utils.errors import make_error_id, send_safe_error
from bot.utils.time_blocks import date_range

if TYPE_CHECKING:
    from bot.bot import GameFinder


def _normalize_tag_name(name: str) -> str:
    import re

    s = name.lower()
    s = s.replace("&", "n").replace("'", "")
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


def find_near_duplicates(tags: list[dict]) -> list[tuple[dict, dict]]:
    by_cat: dict[str, list[dict]] = {}
    for t in tags:
        by_cat.setdefault(t["category"], []).append(t)
    dupes = []
    for cat_tags in by_cat.values():
        for i, a in enumerate(cat_tags):
            for b in cat_tags[i + 1 :]:
                if _normalize_tag_name(a["name"]) == _normalize_tag_name(b["name"]):
                    dupes.append((a, b))
    return dupes


log = logging.getLogger(__name__)


class ConfirmDeleteView(discord.ui.View):
    def __init__(self, db, user_id: int) -> None:
        super().__init__(timeout=60)
        self.db = db
        self.user_id = user_id

    @discord.ui.button(label="Confirm Delete", style=discord.ButtonStyle.red, emoji="⚠️")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("Not your request.", ephemeral=True)
            return
        await queries.delete_user_data(self.db, self.user_id)
        await interaction.response.edit_message(
            content="All your data has been deleted.", view=None
        )
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.grey)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="Cancelled.", view=None)
        self.stop()


class AdminCog(commands.Cog):
    def __init__(self, bot: GameFinder) -> None:
        self.bot = bot

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        error_id = make_error_id()
        log.exception("Admin command error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)

    @app_commands.command(name="setup", description="Configure GameFinder for this server")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        threshold="Minimum players to highlight a window (default 4)",
        forecast_weeks="How many weeks ahead to show (1-12, default 3)",
        timezone="Server timezone (start typing to search)",
        scheduling_channel="Channel for game posts and notifications",
        morning_start="Morning block start hour (0-23, default 9)",
        morning_end="Morning block end hour (default 12)",
        afternoon_start="Afternoon start (default 12)",
        afternoon_end="Afternoon end (default 17)",
        evening_start="Evening start (default 17)",
        evening_end="Evening end (default 22)",
    )
    async def setup(
        self,
        interaction: discord.Interaction,
        threshold: int | None = None,
        forecast_weeks: int | None = None,
        timezone: str | None = None,
        scheduling_channel: discord.TextChannel | None = None,
        morning_start: int | None = None,
        morning_end: int | None = None,
        afternoon_start: int | None = None,
        afternoon_end: int | None = None,
        evening_start: int | None = None,
        evening_end: int | None = None,
    ) -> None:
        await queries.ensure_guild(self.bot.db, interaction.guild_id)

        if timezone and timezone not in available_timezones():
            await interaction.response.send_message(
                f"Unknown timezone `{timezone}`.", ephemeral=True
            )
            return

        if forecast_weeks is not None and not 1 <= forecast_weeks <= 12:
            await interaction.response.send_message("forecast_weeks must be 1-12.", ephemeral=True)
            return

        kwargs = {}
        if threshold is not None:
            kwargs["threshold"] = threshold
        if forecast_weeks is not None:
            kwargs["forecast_weeks"] = forecast_weeks
        if timezone is not None:
            kwargs["timezone"] = timezone
        if scheduling_channel is not None:
            kwargs["scheduling_channel_id"] = scheduling_channel.id
        if morning_start is not None:
            kwargs["morning_start"] = morning_start
        if morning_end is not None:
            kwargs["morning_end"] = morning_end
        if afternoon_start is not None:
            kwargs["afternoon_start"] = afternoon_start
        if afternoon_end is not None:
            kwargs["afternoon_end"] = afternoon_end
        if evening_start is not None:
            kwargs["evening_start"] = evening_start
        if evening_end is not None:
            kwargs["evening_end"] = evening_end

        if kwargs:
            await queries.update_guild_config(self.bot.db, interaction.guild_id, **kwargs)

        config = await queries.get_guild_config(self.bot.db, interaction.guild_id)
        channel_str = (
            f"<#{config['scheduling_channel_id']}>"
            if config["scheduling_channel_id"]
            else "Any channel"
        )
        await interaction.response.send_message(
            f"Server configured:\n"
            f"- Scheduling channel: {channel_str}\n"
            f"- Threshold: {config['threshold']}\n"
            f"- Forecast: {config['forecast_weeks']} weeks\n"
            f"- Timezone: {config['timezone']}\n"
            f"- Morning: {config['morning_start']:02d}:00–{config['morning_end']:02d}:00\n"
            f"- Afternoon: {config['afternoon_start']:02d}:00–{config['afternoon_end']:02d}:00\n"
            f"- Evening: {config['evening_start']:02d}:00–{config['evening_end']:02d}:00",
            ephemeral=True,
        )

    @setup.autocomplete("timezone")
    async def setup_tz_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        from bot.utils.timezone import timezone_autocomplete

        return await timezone_autocomplete(interaction, current)

    @app_commands.command(name="nudge", description="Prompt members to submit availability")
    @app_commands.default_permissions(manage_guild=True)
    async def nudge(self, interaction: discord.Interaction) -> None:
        config = await queries.get_guild_config(self.bot.db, interaction.guild_id)
        if not config:
            await queries.ensure_guild(self.bot.db, interaction.guild_id)
            config = await queries.get_guild_config(self.bot.db, interaction.guild_id)

        start = datetime.date.today()
        dates = date_range(start, weeks=config["forecast_weeks"])
        date_from = dates[0].isoformat()
        date_to = dates[-1].isoformat()

        respondents = await queries.count_respondents(
            self.bot.db, interaction.guild_id, date_from, date_to
        )

        await interaction.response.send_message(
            f"\U0001f3b2 **Time to mark your availability!**\n"
            f"{respondents} members have responded so far. "
            f"Run `/available` to let DMs know when you're free!",
        )

    @app_commands.command(name="stats", description="View server scheduling stats")
    async def stats(self, interaction: discord.Interaction) -> None:
        config = await queries.get_guild_config(self.bot.db, interaction.guild_id)
        if not config:
            await queries.ensure_guild(self.bot.db, interaction.guild_id)
            config = await queries.get_guild_config(self.bot.db, interaction.guild_id)

        start = datetime.date.today()
        dates = date_range(start, weeks=config["forecast_weeks"])
        date_from = dates[0].isoformat()
        date_to = dates[-1].isoformat()

        stats = await queries.get_guild_stats(self.bot.db, interaction.guild_id, date_from, date_to)

        top_lines = []
        for w in stats["top_windows"]:
            top_lines.append(f"{w['count']} players — {w['date']} {w['block'].capitalize()}")

        embed = discord.Embed(
            title="\U0001f4ca Server Stats",
            color=discord.Color.blue(),
        )
        embed.add_field(name="Respondents", value=str(stats["respondents"]), inline=True)
        embed.add_field(name="Games This Period", value=str(stats["games_count"]), inline=True)
        if top_lines:
            embed.add_field(name="Top Windows", value="\n".join(top_lines), inline=False)

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="widget", description="Post a live stats widget that auto-updates")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(channel="Channel to post widget in (default: current)")
    @require_feature("widget")
    async def widget(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        target = channel or interaction.channel
        embed = await self._build_widget_embed(interaction.guild_id)

        # Remove old widget if exists
        config = await queries.get_guild_config(self.bot.db, interaction.guild_id)
        if config and config.get("widget_message_id") and config.get("widget_channel_id"):
            try:
                old_ch = interaction.guild.get_channel(config["widget_channel_id"])
                if old_ch:
                    old_msg = await old_ch.fetch_message(config["widget_message_id"])
                    await old_msg.delete()
            except (discord.NotFound, discord.HTTPException):
                pass

        msg = await target.send(embed=embed)
        with contextlib.suppress(discord.HTTPException):
            await msg.pin()

        await queries.update_guild_config(
            self.bot.db,
            interaction.guild_id,
            widget_message_id=msg.id,
            widget_channel_id=msg.channel.id,
        )
        await interaction.followup.send(
            f"\U0001f4ca Widget posted in {target.mention}! Updates every hour.",
            ephemeral=True,
        )

    async def _build_widget_embed(self, guild_id: int) -> discord.Embed:
        config = await queries.get_guild_config(self.bot.db, guild_id)
        if not config:
            await queries.ensure_guild(self.bot.db, guild_id)
            config = await queries.get_guild_config(self.bot.db, guild_id)

        start = datetime.date.today()
        dates = date_range(start, weeks=config["forecast_weeks"])
        date_from = dates[0].isoformat()
        date_to = dates[-1].isoformat()

        stats = await queries.get_guild_stats(self.bot.db, guild_id, date_from, date_to)
        games = await queries.list_games(self.bot.db, guild_id, status="open")
        full_games = await queries.list_games(self.bot.db, guild_id, status="full")
        campaigns = await queries.list_campaigns(self.bot.db, guild_id)

        embed = discord.Embed(
            title="\U0001f3b2 GameFinder Dashboard",
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(datetime.UTC),
        )

        # Response rate
        embed.add_field(
            name="\U0001f4ca Availability",
            value=(
                f"**{stats['respondents']}** players responded\n"
                f"{config['forecast_weeks']} week window"
            ),
            inline=True,
        )

        # Games
        embed.add_field(
            name="\U0001f3b2 Games",
            value=(
                f"**{len(games)}** open\n"
                f"**{len(full_games)}** confirmed\n"
                f"**{stats['games_count']}** total"
            ),
            inline=True,
        )

        # Campaigns
        embed.add_field(
            name="\U0001f3af Campaigns",
            value=f"**{len(campaigns)}** active",
            inline=True,
        )

        # Top windows
        if stats["top_windows"]:
            top = stats["top_windows"][:3]
            lines = []
            for w in top:
                lines.append(f"• **{w['count']}** players — {w['date']} {w['block'].capitalize()}")
            embed.add_field(
                name="\U0001f525 Best Windows",
                value="\n".join(lines),
                inline=False,
            )

        # Upcoming games
        if games:
            game_lines = []
            for g in games[:3]:
                counts = await queries.get_rsvp_counts(self.bot.db, guild_id, g["id"])
                going = counts.get("going", 0)
                game_lines.append(
                    f"• **{g['title']}** — {g['slot_date']} (✅ {going}/{g['player_cap']})"
                )
            embed.add_field(
                name="\U0001f4c5 Upcoming Games",
                value="\n".join(game_lines),
                inline=False,
            )

        embed.set_footer(text="Auto-updates hourly • /available to participate")
        return embed

    @app_commands.command(name="data-delete", description="Delete all your data from this bot")
    async def data_delete(self, interaction: discord.Interaction) -> None:
        view = ConfirmDeleteView(self.bot.db, interaction.user.id)
        await interaction.response.send_message(
            "**Warning:** This will permanently delete all your data "
            "(availability, RSVPs, timezone). This cannot be undone.",
            view=view,
            ephemeral=True,
        )

    @app_commands.command(
        name="simulate-rsvp", description="[Dev] Simulate mock player RSVPs on a game"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        game_id="Game ID to RSVP on",
        going="Number of Going RSVPs",
        maybe="Number of Maybe RSVPs",
        spectators="Number of Spectators",
    )
    async def simulate_rsvp(
        self,
        interaction: discord.Interaction,
        game_id: int,
        going: int = 4,
        maybe: int = 1,
        spectators: int = 1,
    ) -> None:
        if not self.bot.config.dev_mode:
            await interaction.response.send_message(
                "Dev commands disabled. Set DEV_MODE=1.", ephemeral=True
            )
            return
        game = await queries.get_game(self.bot.db, game_id, interaction.guild_id)
        if not game:
            await interaction.response.send_message("Game not found.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        mock_uid = 900001
        results = {"going": 0, "maybe": 0, "spectator": 0}
        for _ in range(going):
            await queries.upsert_rsvp(self.bot.db, interaction.guild_id, game_id, mock_uid, "going")
            results["going"] += 1
            mock_uid += 1
        for _ in range(maybe):
            await queries.upsert_rsvp(self.bot.db, interaction.guild_id, game_id, mock_uid, "maybe")
            results["maybe"] += 1
            mock_uid += 1
        for _ in range(spectators):
            await queries.upsert_rsvp(
                self.bot.db, interaction.guild_id, game_id, mock_uid, "spectator"
            )
            results["spectator"] += 1
            mock_uid += 1

        counts = await queries.get_rsvp_counts(self.bot.db, interaction.guild_id, game_id)
        total_going = counts.get("going", 0)

        # Update embed if we have message location
        if game.get("message_id") and game.get("channel_id"):
            try:
                channel = interaction.guild.get_channel(game["channel_id"])
                if channel:
                    msg = await channel.fetch_message(game["message_id"])
                    if msg.embeds:
                        from bot.cogs.games import _format_rsvp_field

                        embed = msg.embeds[0].copy()
                        for i, field in enumerate(embed.fields):
                            if field.name == "RSVPs":
                                embed.set_field_at(
                                    i, name="RSVPs", value=_format_rsvp_field(counts), inline=False
                                )
                                break
                        await msg.edit(embed=embed)
            except Exception as e:
                log.warning("Failed to update embed: %s", e)

        # Check quorum + create Discord event
        quorum_msg = ""
        if total_going >= game["player_cap"] and game["status"] == "open":
            await queries.update_game_status(self.bot.db, game_id, interaction.guild_id, "full")
            from bot.cogs.games import create_game_event

            event = await create_game_event(
                self.bot, interaction.guild, game, game_id, interaction.guild_id
            )
            quorum_msg = f"\n\U0001f389 **Quorum reached!** ({total_going}/{game['player_cap']})"
            if event:
                quorum_msg += " — Discord Event created!"

                config = await queries.get_guild_config(self.bot.db, interaction.guild_id)
                post_channel = interaction.channel
                if config and config["scheduling_channel_id"]:
                    ch = interaction.guild.get_channel(config["scheduling_channel_id"])
                    if ch:
                        post_channel = ch

                await post_channel.send(
                    f"\U0001f389 **{game['title']}** reached quorum! "
                    f"({total_going}/{game['player_cap']} Going) — Event created!"
                )
                # DM real Going players with event link
                rsvps = await queries.get_rsvps(self.bot.db, interaction.guild_id, game_id)
                for r in rsvps:
                    if r["status"] == "going" and r["user_id"] < 900000:
                        try:
                            member = interaction.guild.get_member(r["user_id"])
                            if not member:
                                member = await interaction.guild.fetch_member(r["user_id"])
                            await member.send(
                                f"\U0001f3b2 **{game['title']}** is confirmed!\n\n"
                                f"Click to join the Discord Event and get reminders:\n"
                                f"{event.url}"
                            )
                        except Exception:
                            log.debug("Could not DM user %d", r["user_id"])
            else:
                quorum_msg += " — Event creation failed (check bot permissions)"

        await interaction.followup.send(
            f"Simulated RSVPs on game #{game_id}:\n"
            f"✅ {results['going']} Going | \U0001f914 {results['maybe']} Maybe | "
            f"\U0001f440 {results['spectator']} Spectator\n"
            f"Total Going: {total_going}/{game['player_cap']}{quorum_msg}",
            ephemeral=True,
        )

    @app_commands.command(
        name="simulate-roster", description="[Dev] Simulate mock players joining a campaign roster"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        campaign_id="Campaign ID",
        count="Number of players to add",
    )
    async def simulate_roster(
        self,
        interaction: discord.Interaction,
        campaign_id: int,
        count: int = 4,
    ) -> None:
        if not self.bot.config.dev_mode:
            await interaction.response.send_message(
                "Dev commands disabled. Set DEV_MODE=1.", ephemeral=True
            )
            return
        campaign = await queries.get_campaign(self.bot.db, campaign_id, interaction.guild_id)
        if not campaign:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        mock_uid = 900101
        added = 0
        for _ in range(count):
            await queries.add_to_roster(self.bot.db, interaction.guild_id, campaign_id, mock_uid)
            added += 1
            mock_uid += 1

        roster = await queries.get_roster(self.bot.db, interaction.guild_id, campaign_id)

        # Update embed
        if campaign.get("message_id") and campaign.get("channel_id"):
            try:
                channel = interaction.guild.get_channel(campaign["channel_id"])
                if channel:
                    msg = await channel.fetch_message(campaign["message_id"])
                    if msg.embeds:
                        config = await queries.get_guild_config(self.bot.db, interaction.guild_id)
                        from bot.cogs.campaigns import _campaign_embed

                        embed = _campaign_embed(campaign, config, len(roster))
                        await msg.edit(embed=embed)
            except Exception as e:
                log.warning("Failed to update campaign embed: %s", e)

        await interaction.followup.send(
            f"Added {added} mock players to campaign #{campaign_id}.\n"
            f"Roster: {len(roster)}/{campaign['player_max']}",
            ephemeral=True,
        )

    @app_commands.command(
        name="autopilot-fire",
        description="[Admin] Manually trigger autopilot scheduler jobs now",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        phase="Which scheduler phase to fire",
    )
    @app_commands.choices(
        phase=[
            app_commands.Choice(name="send — DM roster members", value="send"),
            app_commands.Choice(name="check — evaluate quorum", value="check"),
            app_commands.Choice(name="both — send then check", value="both"),
            app_commands.Choice(name="diagnose — show state without acting", value="diagnose"),
            app_commands.Choice(name="reset — clear stale sessions and retry", value="reset"),
        ]
    )
    async def autopilot_fire(
        self,
        interaction: discord.Interaction,
        phase: app_commands.Choice[str] = None,
    ) -> None:
        chosen = phase.value if phase else "both"
        await interaction.response.defer(ephemeral=True)
        guild_id = interaction.guild_id
        db = self.bot.db
        lines = []

        feature_on = await queries.is_feature_enabled(db, guild_id, "session_autopilot")
        lines.append(f"Feature `session_autopilot`: {'ON' if feature_on else 'OFF'}")
        if not feature_on:
            lines.append("Enable with `/gf-config feature name:session_autopilot toggle:on`")
            await interaction.followup.send("\n".join(lines), ephemeral=True)
            return

        campaigns = await db.fetch_all(
            "SELECT * FROM campaigns WHERE guild_id = ? AND auto_confirm = 1 AND status = 'active'",
            (guild_id,),
        )
        lines.append(f"Active campaigns with autopilot: **{len(campaigns)}**")

        if not campaigns:
            all_camps = await db.fetch_all(
                "SELECT id, title, auto_confirm, status FROM campaigns WHERE guild_id = ?",
                (guild_id,),
            )
            for c in all_camps:
                ac = c["auto_confirm"]
                lines.append(
                    f"  #{c['id']} {c['title']} — auto={ac}, status={c['status']}"
                )
            if not all_camps:
                lines.append("  No campaigns exist. Create one with `/campaign-create`")
            await interaction.followup.send("\n".join(lines), ephemeral=True)
            return

        import datetime as dt

        from bot.cogs.campaigns import _session_dates

        for campaign in campaigns:
            lines.append(f"\n**{campaign['title']}** (#{campaign['id']})")
            done = campaign["sessions_completed"]
            total = campaign["session_count"]
            remaining = total - done
            lines.append(f"  Sessions: {done}/{total} done, {remaining} left")

            if remaining <= 0:
                lines.append("  SKIP: no sessions remaining")
                continue

            future_dates = _session_dates(
                dt.date.today(), campaign["day_of_week"], campaign["cadence"], 2,
            )
            if not future_dates:
                lines.append("  SKIP: no future dates found")
                continue

            next_date = future_dates[0]
            lead_target = dt.date.today() + dt.timedelta(days=campaign["lead_time_days"])
            dow = campaign["day_of_week"]
            blk = campaign["block"]
            lines.append(f"  Next session: {next_date} (day={dow}, block={blk})")
            lines.append(f"  Lead window: today+{campaign['lead_time_days']}d = {lead_target}")

            if next_date > lead_target:
                lines.append(f"  SKIP: {next_date} beyond lead {lead_target}")
                continue

            lines.append("  Within lead window")

            roster = await queries.get_roster(db, guild_id, campaign["id"])
            active = [r for r in roster if r["status"] == "active"]
            lines.append(f"  Roster: {len(active)} active members")
            for r in active:
                member = interaction.guild.get_member(r["user_id"])
                name = member.display_name if member else f"(unknown {r['user_id']})"
                lines.append(f"    - {name}")

            if not active:
                lines.append("  SKIP: no active roster members")
                continue

        if chosen == "diagnose":
            # Show existing sessions/confirmations
            sessions = await db.fetch_all(
                "SELECT s.* FROM sessions s"
                " JOIN campaigns c ON s.campaign_id = c.id"
                " WHERE c.guild_id = ? AND s.status = 'scheduled'",
                (guild_id,),
            )
            if sessions:
                lines.append(f"\n**Pending sessions:** {len(sessions)}")
                for s in sessions:
                    confs = await db.fetch_all(
                        "SELECT * FROM session_confirmations"
                        " WHERE session_id = ?",
                        (s["id"],),
                    )
                    lines.append(
                        f"  Session #{s['id']}: campaign={s['campaign_id']}"
                        f" date={s['date']} confirmations={len(confs)}"
                    )
            await interaction.followup.send("\n".join(lines), ephemeral=True)
            return

        from bot.scheduler import _session_confirm_check, _session_confirm_send

        if chosen == "reset":
            await db.execute(
                "DELETE FROM session_confirmations"
                " WHERE session_id IN ("
                "   SELECT s.id FROM sessions s"
                "   JOIN campaigns c ON s.campaign_id = c.id"
                "   WHERE c.guild_id = ? AND s.status = 'scheduled'"
                " )",
                (guild_id,),
            )
            await db.execute(
                "DELETE FROM sessions WHERE id IN ("
                "   SELECT s.id FROM sessions s"
                "   JOIN campaigns c ON s.campaign_id = c.id"
                "   WHERE c.guild_id = ? AND s.status = 'scheduled'"
                ")",
                (guild_id,),
            )
            lines.append("\n**Reset:** cleared stale sessions + confirmations")
            await _session_confirm_send(self.bot)
            lines.append("**Send phase executed** — check DMs")
            await interaction.followup.send("\n".join(lines), ephemeral=True)
            return

        if chosen in ("send", "both"):
            await _session_confirm_send(self.bot)
            lines.append("\n**Send phase executed** — check DMs")
        if chosen in ("check", "both"):
            await _session_confirm_check(self.bot)
            lines.append("**Check phase executed** — quorum evaluated")

        await interaction.followup.send("\n".join(lines), ephemeral=True)

    @app_commands.command(
        name="dev-seed",
        description="[Admin] Seed test data: availability, tags, features for /windows testing",
    )
    @app_commands.default_permissions(manage_guild=True)
    async def dev_seed(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        db = self.bot.db
        caller = interaction.user.id
        await interaction.response.defer(ephemeral=True)

        # Enable all features
        for feat in queries.VALID_FEATURES:
            await queries.set_feature(db, guild_id, feat, True)

        today = datetime.date.today()
        tomorrow = today + datetime.timedelta(days=1)
        fake_users = [caller, caller + 1, caller + 2, caller + 3, caller + 4]
        for uid in fake_users:
            await queries.ensure_user(db, uid)

        # Oneshot: tomorrow + day after, evening — all 5 users
        for days_ahead in [1, 2, 3]:
            d = (today + datetime.timedelta(days=days_ahead)).isoformat()
            for uid in fake_users:
                await queries.upsert_availability(db, guild_id, uid, d, "evening")

        # Campaign-viable: same weekday as tomorrow, 3 consecutive weeks, evening
        next_occurrence = tomorrow
        for week in range(3):
            d = (next_occurrence + datetime.timedelta(weeks=week)).isoformat()
            for uid in fake_users[:4]:
                await queries.upsert_availability(db, guild_id, uid, d, "evening")

        # Also seed some afternoon slots for variety
        for week in range(3):
            d = (next_occurrence + datetime.timedelta(weeks=week)).isoformat()
            for uid in fake_users[:3]:
                await queries.upsert_availability(db, guild_id, uid, d, "afternoon")

        # Tags: create system + tone tags, assign to fake users
        tag_ids = []
        for cat, name in [
            ("system", "D&D 5e"),
            ("system", "Pathfinder"),
            ("tone", "Serious"),
            ("tone", "Casual"),
        ]:
            tid = await queries.create_tag(db, guild_id, cat, name, caller)
            if tid:
                tag_ids.append((cat, name, tid))

        # Assign tags to users
        dnd_id = next((t[2] for t in tag_ids if t[1] == "D&D 5e"), None)
        pf_id = next((t[2] for t in tag_ids if t[1] == "Pathfinder"), None)
        serious_id = next((t[2] for t in tag_ids if t[1] == "Serious"), None)
        casual_id = next((t[2] for t in tag_ids if t[1] == "Casual"), None)

        assignments = {
            fake_users[0]: [dnd_id, serious_id],
            fake_users[1]: [dnd_id, casual_id],
            fake_users[2]: [dnd_id, serious_id],
            fake_users[3]: [pf_id, casual_id],
            fake_users[4]: [pf_id],
        }
        for uid, tids in assignments.items():
            valid = [t for t in tids if t is not None]
            if valid:
                await queries.set_player_tags(db, guild_id, uid, valid)

        day_name = tomorrow.strftime("%A")
        lines = [
            "**Test data seeded:**",
            f"- 5 users with availability (next 3 days evening + 3 weeks {day_name})",
            f"- Campaign-viable: {day_name} evening (4), {day_name} afternoon (3)",
            "- Tags: D&D 5e, Pathfinder, Serious, Casual — assigned to users",
            "- All features enabled",
            "",
            "**Test with:** `/windows`",
            "**Clean up:** `/dev-reset scope:all`",
        ]
        await interaction.followup.send("\n".join(lines), ephemeral=True)

    @app_commands.command(
        name="dev-reset",
        description="[Admin] Wipe all game/campaign/autopilot data for this server",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        scope="What to reset",
    )
    @app_commands.choices(
        scope=[
            app_commands.Choice(
                name="all — games, campaigns, sessions, RSVPs, availability",
                value="all",
            ),
            app_commands.Choice(
                name="autopilot — sessions + confirmations only",
                value="autopilot",
            ),
        ]
    )
    async def dev_reset(
        self,
        interaction: discord.Interaction,
        scope: app_commands.Choice[str],
    ) -> None:
        guild_id = interaction.guild_id
        db = self.bot.db

        if scope.value == "all":
            await queries.delete_guild_data(db, guild_id)
            await queries.ensure_guild(db, guild_id)
            for feat in queries.VALID_FEATURES:
                await queries.set_feature(db, guild_id, feat, True)
            await interaction.response.send_message(
                "All data wiped. Guild re-initialized with all features ON. "
                "Run `/setup` to reconfigure.",
                ephemeral=True,
            )
        else:
            campaign_ids = await db.fetch_all(
                "SELECT id FROM campaigns WHERE guild_id = ?",
                (guild_id,),
            )
            count = 0
            for row in campaign_ids:
                sids = await db.fetch_all(
                    "SELECT id FROM sessions WHERE campaign_id = ?",
                    (row["id"],),
                )
                for s in sids:
                    await db.execute(
                        "DELETE FROM session_confirmations"
                        " WHERE session_id = ?",
                        (s["id"],),
                    )
                    count += 1
                await db.execute(
                    "DELETE FROM sessions WHERE campaign_id = ?",
                    (row["id"],),
                )
                await db.execute(
                    "DELETE FROM backfill_requests"
                    " WHERE campaign_id = ?",
                    (row["id"],),
                )
            await interaction.response.send_message(
                f"Autopilot reset: {count} sessions + confirmations cleared. "
                "Campaigns and rosters intact.",
                ephemeral=True,
            )

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        log.info(
            "Removed from guild %s (%d) — scheduling data deletion in 30 days", guild.name, guild.id
        )
        if hasattr(self.bot, "_scheduler"):
            from apscheduler.triggers.date import DateTrigger

            run_date = datetime.datetime.now() + datetime.timedelta(days=30)
            self.bot._scheduler.add_job(
                self._delete_guild_data,
                DateTrigger(run_date=run_date),
                args=[guild.id],
                id=f"guild_delete_{guild.id}",
                replace_existing=True,
            )

    async def _delete_guild_data(self, guild_id: int) -> None:
        log.info("Executing scheduled data deletion for guild %d", guild_id)
        await queries.delete_guild_data(self.bot.db, guild_id)


async def setup(bot: GameFinder) -> None:
    await bot.add_cog(AdminCog(bot))
