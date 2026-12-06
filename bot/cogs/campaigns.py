from __future__ import annotations

import contextlib
import datetime
import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from bot.cogs.settings import require_feature
from bot.db import queries
from bot.utils.errors import make_error_id, send_safe_error
from bot.utils.formatting import (
    extract_id_from_footer,
    get_guild_config,
    make_block_config,
)
from bot.utils.time_blocks import (
    BLOCK_LABELS,
    block_to_utc_range,
    utc_to_discord_timestamp,
)

if TYPE_CHECKING:
    from bot.bot import GameFinder

log = logging.getLogger(__name__)

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
CADENCE_LABELS = {"weekly": "Weekly", "biweekly": "Biweekly"}
MAX_SESSIONS = 52


def _next_weekday(
    weekday: int,
    after: datetime.date | None = None,
    cadence: str = "weekly",
    anchor: datetime.date | None = None,
) -> datetime.date:
    d = after or datetime.date.today()
    while d.weekday() != weekday:
        d += datetime.timedelta(days=1)
    if cadence == "biweekly" and anchor:
        delta = (d - anchor).days
        remainder = delta % 14
        if remainder != 0:
            d += datetime.timedelta(days=14 - remainder)
    return d


def _session_dates(
    start: datetime.date, weekday: int, cadence: str, count: int
) -> list[datetime.date]:
    dates = []
    d = _next_weekday(weekday, start)
    step = 14 if cadence == "biweekly" else 7
    for _ in range(count):
        dates.append(d)
        d += datetime.timedelta(days=step)
    return dates


def _campaign_embed(campaign: dict, config: dict, roster_count: int) -> discord.Embed:
    bc = make_block_config(config)
    server_tz = config["timezone"]
    day_name = DAY_NAMES[campaign["day_of_week"]]

    sample_date = _next_weekday(campaign["day_of_week"])
    start_dt, end_dt = block_to_utc_range(sample_date, campaign["block"], server_tz, bc)
    s_ts = utc_to_discord_timestamp(start_dt, "t")
    e_ts = utc_to_discord_timestamp(end_dt, "t")

    progress = campaign["sessions_completed"]
    total = campaign["session_count"]
    bar_len = 10
    filled = int((progress / total) * bar_len) if total > 0 else 0
    progress_bar = "\U0001f7e9" * filled + "⬜" * (bar_len - filled)

    dates = _session_dates(
        datetime.date.today(),
        campaign["day_of_week"],
        campaign["cadence"],
        min(3, total - progress),
    )
    upcoming_parts = []
    for d in dates:
        ts = utc_to_discord_timestamp(
            block_to_utc_range(d, campaign["block"], server_tz, bc)[0], "D"
        )
        upcoming_parts.append(f"• {ts}")
    upcoming = "\n".join(upcoming_parts)

    embed = discord.Embed(
        title=f"\U0001f3af {campaign['title']}",
        description=campaign["description"] or "",
        color=discord.Color.blue(),
    )
    embed.add_field(
        name="Schedule",
        value=f"{CADENCE_LABELS.get(campaign['cadence'], campaign['cadence'])} • "
        f"Every **{day_name}** {s_ts}–{e_ts}",
        inline=False,
    )
    embed.add_field(
        name="Progress",
        value=f"{progress_bar}  {progress}/{total} sessions",
        inline=True,
    )
    embed.add_field(
        name="Roster",
        value=f"{roster_count}/{campaign['player_max']} players",
        inline=True,
    )
    embed.add_field(name="Min Players", value=str(campaign["player_min"]), inline=True)
    if upcoming:
        embed.add_field(name="Next Sessions", value=upcoming, inline=False)
    embed.set_footer(text=f"Campaign #{campaign['id']}")
    return embed


class RosterView(discord.ui.View):
    """Join/leave campaign roster. Persistent."""

    def __init__(self, db=None) -> None:
        super().__init__(timeout=None)
        self.db = db

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        error_id = make_error_id()
        log.exception("Roster error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)

    @discord.ui.button(
        label="Join Roster", style=discord.ButtonStyle.green, custom_id="campaign:join", emoji="✅"
    )
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle(interaction, "join")

    @discord.ui.button(
        label="Leave", style=discord.ButtonStyle.red, custom_id="campaign:leave", emoji="\U0001f44b"
    )
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle(interaction, "leave")

    @discord.ui.button(
        label="Spectate",
        style=discord.ButtonStyle.grey,
        custom_id="campaign:spectate",
        emoji="\U0001f440",
    )
    async def spectate(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle(interaction, "spectate")

    @discord.ui.button(
        label="Autopilot",
        style=discord.ButtonStyle.primary,
        custom_id="campaign:autopilot",
        emoji="⚡",
    )
    async def autopilot(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not self.db:
            self.db = interaction.client.db
        campaign_id = self._extract_id(interaction.message)
        if not campaign_id:
            await interaction.response.send_message(
                "Campaign not found.", ephemeral=True
            )
            return
        campaign = await queries.get_campaign(
            self.db, campaign_id, interaction.guild_id
        )
        if not campaign:
            await interaction.response.send_message(
                "Campaign not found.", ephemeral=True
            )
            return
        if campaign["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "Only the campaign creator can configure autopilot.",
                ephemeral=True,
            )
            return
        from bot.cogs.autopilot import AutopilotSettingsView

        view = AutopilotSettingsView(
            self.db, campaign_id, interaction.guild_id
        )
        embed = view.build_embed(campaign)
        await interaction.response.send_message(
            embed=embed, view=view, ephemeral=True
        )

    async def _handle(self, interaction: discord.Interaction, action: str) -> None:
        if not self.db:
            self.db = interaction.client.db

        campaign_id = self._extract_id(interaction.message)
        if not campaign_id:
            await interaction.response.send_message("Could not find campaign.", ephemeral=True)
            return

        campaign = await queries.get_campaign(self.db, campaign_id, interaction.guild_id)
        if not campaign:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return

        if action == "join":
            roster = await queries.get_roster(self.db, interaction.guild_id, campaign_id)
            if len(roster) >= campaign["player_max"]:
                await interaction.response.send_message(
                    f"Roster full ({campaign['player_max']}/{campaign['player_max']}). "
                    f"You can Spectate instead.",
                    ephemeral=True,
                )
                return
            await queries.add_to_roster(
                self.db, interaction.guild_id, campaign_id, interaction.user.id
            )
            await interaction.response.send_message(
                f"✅ Joined **{campaign['title']}** roster!", ephemeral=True
            )
        elif action == "leave":
            await queries.remove_from_roster(
                self.db, interaction.guild_id, campaign_id, interaction.user.id
            )
            await interaction.response.send_message(
                f"\U0001f44b Left **{campaign['title']}** roster.", ephemeral=True
            )
            if await queries.is_feature_enabled(
                self.db, interaction.guild_id, "session_autopilot"
            ):
                from bot.cogs.autopilot import check_vacancy

                await check_vacancy(
                    interaction.client, interaction.guild_id, campaign_id
                )
        elif action == "spectate":
            await interaction.response.send_message(
                f"\U0001f440 Watching **{campaign['title']}**. You'll see updates.", ephemeral=True
            )

        # Update embed with new roster count
        roster = await queries.get_roster(self.db, interaction.guild_id, campaign_id)
        config = await get_guild_config(self.db, interaction.guild_id)
        embed = _campaign_embed(campaign, config, len(roster))
        with contextlib.suppress(discord.HTTPException):
            await interaction.message.edit(embed=embed)

    def _extract_id(self, message: discord.Message | None) -> int | None:
        if not message or not message.embeds:
            return None
        return extract_id_from_footer(message.embeds[0])


class CampaignsCog(commands.Cog):
    def __init__(self, bot: GameFinder) -> None:
        self.bot = bot

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        error_id = make_error_id()
        log.exception("Campaign command error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)

    @app_commands.command(name="campaign-create", description="Start a recurring campaign")
    @app_commands.describe(
        title="Campaign title (e.g. Curse of Strahd)",
        description="What players should know",
        day="Day of week for sessions",
        block="Time block",
        sessions="Number of sessions (1-52)",
        cadence="Weekly or biweekly",
        player_min="Minimum players needed (default 3)",
        player_max="Maximum roster size (default 6)",
        system="Game system (e.g. D&D 5e)",
        tone="Tone/vibe (e.g. Heroic, Grimdark)",
        setting="Setting/world (e.g. High Fantasy, Star Wars)",
    )
    @app_commands.choices(
        day=[app_commands.Choice(name=d, value=i) for i, d in enumerate(DAY_NAMES)],
        block=[
            app_commands.Choice(name="Morning (AM)", value="morning"),
            app_commands.Choice(name="Afternoon (MID)", value="afternoon"),
            app_commands.Choice(name="Evening (PM)", value="evening"),
        ],
        cadence=[
            app_commands.Choice(name="Weekly", value="weekly"),
            app_commands.Choice(name="Biweekly", value="biweekly"),
        ],
    )
    @require_feature("campaigns")
    async def campaign_create(
        self,
        interaction: discord.Interaction,
        title: str,
        description: str,
        day: app_commands.Choice[int],
        block: app_commands.Choice[str],
        sessions: int,
        cadence: app_commands.Choice[str] = None,
        player_min: int = 3,
        player_max: int = 6,
        system: str | None = None,
        tone: str | None = None,
        setting: str | None = None,
    ) -> None:
        if not 1 <= sessions <= MAX_SESSIONS:
            await interaction.response.send_message(
                f"Sessions must be 1-{MAX_SESSIONS}.", ephemeral=True
            )
            return
        if player_min < 1 or player_max < player_min:
            await interaction.response.send_message("Invalid player range.", ephemeral=True)
            return

        await interaction.response.defer()

        cadence_val = cadence.value if cadence else "weekly"

        campaign_id = await queries.create_campaign(
            self.bot.db,
            guild_id=interaction.guild_id,
            creator_id=interaction.user.id,
            title=title,
            description=description,
            day_of_week=day.value,
            block=block.value,
            session_count=sessions,
            cadence=cadence_val,
            player_min=player_min,
            player_max=player_max,
        )

        campaign_tag_ids = []
        for cat, val in [("system", system), ("tone", tone), ("setting", setting)]:
            if val:
                tags = await queries.get_tags(self.bot.db, interaction.guild_id, cat)
                match = next((t for t in tags if t["name"].lower() == val.lower()), None)
                if match:
                    campaign_tag_ids.append(match["id"])
                else:
                    tid = await queries.create_tag(
                        self.bot.db, interaction.guild_id, cat, val, interaction.user.id
                    )
                    if tid:
                        campaign_tag_ids.append(tid)
        if campaign_tag_ids:
            await queries.set_campaign_tags(
                self.bot.db, campaign_id, campaign_tag_ids, interaction.guild_id
            )

        await queries.add_to_roster(
            self.bot.db, interaction.guild_id, campaign_id, interaction.user.id
        )

        config = await get_guild_config(self.bot.db, interaction.guild_id)
        campaign = await queries.get_campaign(self.bot.db, campaign_id, interaction.guild_id)
        embed = _campaign_embed(campaign, config, 1)
        embed.set_footer(text=f"Campaign #{campaign_id} · by {interaction.user.display_name}")

        # Post to scheduling channel
        post_channel = interaction.channel
        if config and config["scheduling_channel_id"]:
            ch = interaction.guild.get_channel(config["scheduling_channel_id"])
            if ch:
                post_channel = ch

        view = RosterView(self.bot.db)

        if post_channel == interaction.channel:
            msg = await interaction.followup.send(embed=embed, view=view, wait=True)
        else:
            msg = await post_channel.send(embed=embed, view=view)
            await interaction.followup.send(
                f"Campaign **{title}** posted in {post_channel.mention}!", ephemeral=True
            )

        await queries.update_campaign(
            self.bot.db,
            campaign_id,
            interaction.guild_id,
            message_id=msg.id,
            channel_id=msg.channel.id,
        )

        # Ping consistent players for this slot
        make_block_config(config)
        config["timezone"]
        today = datetime.date.today()
        forecast_end = (today + datetime.timedelta(weeks=config["forecast_weeks"])).isoformat()

        consistent = await queries.get_consistent_players(
            self.bot.db,
            interaction.guild_id,
            today.isoformat(),
            forecast_end,
            min_weeks=3,
        )
        matching = [
            s for s in consistent if s["weekday"] == day.value and s["block"] == block.value
        ]

        if matching and matching[0]["players"]:
            player_ids = matching[0]["players"]
            mentions = [f"<@{uid}>" for uid in player_ids if uid != interaction.user.id]
            if mentions:
                await post_channel.send(
                    f"\U0001f3af **{title}** — {cadence_val} campaign!\n"
                    f"You're consistently free for this slot: {' '.join(mentions[:15])}\n"
                    f"Join the roster above if you're in!"
                )

    @app_commands.command(name="campaigns", description="List active campaigns")
    @require_feature("campaigns")
    async def campaigns_list(self, interaction: discord.Interaction) -> None:
        campaigns = await queries.list_campaigns(self.bot.db, interaction.guild_id)
        if not campaigns:
            await interaction.response.send_message("No active campaigns.", ephemeral=True)
            return

        lines = []
        for c in campaigns:
            day_name = DAY_NAMES[c["day_of_week"]]
            roster = await queries.get_roster(self.bot.db, interaction.guild_id, c["id"])
            progress = c["sessions_completed"]
            total = c["session_count"]
            lines.append(
                f"\U0001f3af **#{c['id']}** {c['title']} — "
                f"Every {day_name} {BLOCK_LABELS[c['block']]} • "
                f"{progress}/{total} sessions • {len(roster)} players"
            )

        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @app_commands.command(name="campaign-status", description="View campaign details and roster")
    @app_commands.describe(campaign_id="Campaign ID number")
    @require_feature("campaigns")
    async def campaign_status(self, interaction: discord.Interaction, campaign_id: int) -> None:
        campaign = await queries.get_campaign(self.bot.db, campaign_id, interaction.guild_id)
        if not campaign:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return

        roster = await queries.get_roster(self.bot.db, interaction.guild_id, campaign_id)
        config = await get_guild_config(self.bot.db, interaction.guild_id)

        player_names = []
        for r in roster:
            member = interaction.guild.get_member(r["user_id"])
            player_names.append(member.display_name if member else f"Player #{r['user_id']}")

        embed = _campaign_embed(campaign, config, len(roster))
        if player_names:
            embed.add_field(
                name="Current Roster",
                value=", ".join(player_names),
                inline=False,
            )

        if campaign["auto_confirm"]:
            sessions = await self.bot.db.fetch_all(
                "SELECT * FROM sessions WHERE campaign_id = ?"
                " AND status = 'scheduled' ORDER BY date LIMIT 1",
                (campaign_id,),
            )
            if sessions:
                sess = sessions[0]
                confs = await queries.get_session_confirmations(
                    self.bot.db, sess["id"]
                )
                confirmed = sum(1 for c in confs if c["status"] == "confirmed")
                pending = sum(1 for c in confs if c["status"] == "pending")
                declined = sum(1 for c in confs if c["status"] == "declined")
                embed.add_field(
                    name=f"Next Session — {sess['date']}",
                    value=(
                        f"{confirmed} confirmed, {pending} pending, "
                        f"{declined} declined"
                    ),
                    inline=False,
                )

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="campaign-settings",
        description="Configure autopilot settings for a campaign",
    )
    @app_commands.describe(
        campaign_id="Campaign ID number",
        auto_confirm="Enable session auto-confirmation",
        lead_time="Days before session to send confirmation (1-14)",
        rsvp_cutoff="Hours before session to check quorum (1-72)",
    )
    @require_feature("campaigns")
    async def campaign_settings(
        self,
        interaction: discord.Interaction,
        campaign_id: int,
        auto_confirm: bool | None = None,
        lead_time: int | None = None,
        rsvp_cutoff: int | None = None,
    ) -> None:
        campaign = await queries.get_campaign(
            self.bot.db, campaign_id, interaction.guild_id
        )
        if not campaign:
            await interaction.response.send_message(
                "Campaign not found.", ephemeral=True
            )
            return
        if campaign["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "Only the creator can change settings.",
                ephemeral=True,
            )
            return
        if lead_time is not None and not 1 <= lead_time <= 14:
            await interaction.response.send_message(
                "Lead time must be 1-14 days.", ephemeral=True
            )
            return
        if rsvp_cutoff is not None and not 1 <= rsvp_cutoff <= 72:
            await interaction.response.send_message(
                "RSVP cutoff must be 1-72 hours.", ephemeral=True
            )
            return

        effective_lead = lead_time if lead_time is not None else campaign["lead_time_days"]
        effective_cutoff = rsvp_cutoff if rsvp_cutoff is not None else campaign["rsvp_cutoff_hours"]
        if effective_lead * 24 <= effective_cutoff:
            await interaction.response.send_message(
                f"Lead time ({effective_lead}d = {effective_lead * 24}h) must exceed "
                f"RSVP cutoff ({effective_cutoff}h).",
                ephemeral=True,
            )
            return

        await queries.update_campaign_autopilot(
            self.bot.db,
            campaign_id,
            interaction.guild_id,
            auto_confirm=int(auto_confirm) if auto_confirm is not None else None,
            lead_time_days=lead_time,
            rsvp_cutoff_hours=rsvp_cutoff,
        )
        updated = await queries.get_campaign(
            self.bot.db, campaign_id, interaction.guild_id
        )
        status = "ON" if updated["auto_confirm"] else "OFF"
        await interaction.response.send_message(
            f"**{updated['title']}** autopilot: {status}\n"
            f"Lead time: {updated['lead_time_days']} days, "
            f"RSVP cutoff: {updated['rsvp_cutoff_hours']}h",
            ephemeral=True,
        )

    @app_commands.command(name="campaign-end", description="End a campaign you created")
    @app_commands.describe(campaign_id="Campaign ID number")
    @require_feature("campaigns")
    async def campaign_end(self, interaction: discord.Interaction, campaign_id: int) -> None:
        campaign = await queries.get_campaign(self.bot.db, campaign_id, interaction.guild_id)
        if not campaign:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return
        if campaign["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "Only the creator can end this campaign.", ephemeral=True
            )
            return

        await queries.update_campaign(
            self.bot.db, campaign_id, interaction.guild_id, status="completed"
        )

        roster = await queries.get_roster(self.bot.db, interaction.guild_id, campaign_id)
        if roster:
            config = await get_guild_config(self.bot.db, interaction.guild_id)
            post_channel = interaction.channel
            if config and config["scheduling_channel_id"]:
                ch = interaction.guild.get_channel(config["scheduling_channel_id"])
                if ch:
                    post_channel = ch

            mentions = " ".join(f"<@{r['user_id']}>" for r in roster[:15])
            completed = campaign["sessions_completed"]
            await post_channel.send(
                f"\U0001f3c1 **{campaign['title']}** has wrapped up! "
                f"{completed} sessions completed.\n{mentions}"
            )

        await interaction.response.send_message(f"Campaign #{campaign_id} ended.", ephemeral=True)

    @app_commands.command(
        name="session-complete", description="Mark a campaign session as completed"
    )
    @app_commands.describe(campaign_id="Campaign ID number")
    @require_feature("campaigns")
    async def session_complete(self, interaction: discord.Interaction, campaign_id: int) -> None:
        campaign = await queries.get_campaign(self.bot.db, campaign_id, interaction.guild_id)
        if not campaign:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return
        if campaign["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "Only the creator can mark sessions.", ephemeral=True
            )
            return
        if campaign["status"] != "active":
            await interaction.response.send_message(
                f"Campaign is {campaign['status']}.", ephemeral=True
            )
            return

        new_count = campaign["sessions_completed"] + 1
        await queries.update_campaign(
            self.bot.db, campaign_id, interaction.guild_id, sessions_completed=new_count
        )

        if new_count >= campaign["session_count"]:
            await queries.update_campaign(
                self.bot.db, campaign_id, interaction.guild_id, status="completed"
            )
            roster = await queries.get_roster(self.bot.db, interaction.guild_id, campaign_id)
            config = await get_guild_config(self.bot.db, interaction.guild_id)
            post_channel = interaction.channel
            if config and config["scheduling_channel_id"]:
                ch = interaction.guild.get_channel(config["scheduling_channel_id"])
                if ch:
                    post_channel = ch

            mentions = " ".join(f"<@{r['user_id']}>" for r in roster[:15])
            await post_channel.send(
                f"\U0001f3c1 **{campaign['title']}** is complete! "
                f"{new_count}/{campaign['session_count']} sessions done.\n"
                f"{mentions}"
            )
            await interaction.response.send_message(
                f"\U0001f3c1 Campaign #{campaign_id} complete! "
                f"({new_count}/{campaign['session_count']})",
                ephemeral=True,
            )
        else:
            # Update embed if exists
            if campaign.get("message_id") and campaign.get("channel_id"):
                try:
                    channel = interaction.guild.get_channel(campaign["channel_id"])
                    if channel:
                        msg = await channel.fetch_message(campaign["message_id"])
                        updated = await queries.get_campaign(
                            self.bot.db, campaign_id, interaction.guild_id
                        )
                        roster = await queries.get_roster(
                            self.bot.db, interaction.guild_id, campaign_id
                        )
                        config = await get_guild_config(self.bot.db, interaction.guild_id)
                        embed = _campaign_embed(updated, config, len(roster))
                        await msg.edit(embed=embed)
                except (discord.NotFound, discord.HTTPException):
                    pass

            await interaction.response.send_message(
                f"✅ Session {new_count}/{campaign['session_count']} complete!",
                ephemeral=True,
            )

    @app_commands.command(name="campaign-pause", description="Pause/resume a campaign")
    @app_commands.describe(campaign_id="Campaign ID number")
    @require_feature("campaigns")
    async def campaign_pause(self, interaction: discord.Interaction, campaign_id: int) -> None:
        campaign = await queries.get_campaign(self.bot.db, campaign_id, interaction.guild_id)
        if not campaign:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return
        if campaign["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "Only the creator can pause/resume.", ephemeral=True
            )
            return

        new_status = "active" if campaign["status"] == "paused" else "paused"
        await queries.update_campaign(
            self.bot.db, campaign_id, interaction.guild_id, status=new_status
        )
        label = "resumed" if new_status == "active" else "paused"
        await interaction.response.send_message(f"Campaign #{campaign_id} {label}.", ephemeral=True)


async def setup(bot: GameFinder) -> None:
    await bot.add_cog(CampaignsCog(bot))
