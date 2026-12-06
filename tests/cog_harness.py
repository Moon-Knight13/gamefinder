"""CogHarness — instantiates real cogs with in-memory DB for E2E testing."""

from __future__ import annotations

from dataclasses import dataclass
from unittest.mock import MagicMock

from bot.config import Config
from bot.db import queries
from bot.db.database import Database
from tests.mock_discord import MockChannel, MockChoice, MockGuild, MockInteraction, MockMember


@dataclass
class MockBot:
    db: Database
    config: Config
    tree: MagicMock


class CogHarness:
    def __init__(self, db: Database, bot: MockBot) -> None:
        self.db = db
        self.bot = bot
        self.admin = None
        self.availability = None
        self.games = None
        self.campaigns = None
        self.windows = None
        self.tags = None
        self.calendar = None
        self.settings = None

    @classmethod
    async def create(cls, db: Database) -> CogHarness:
        config = Config(token="test-token", dev_mode=True)
        tree = MagicMock()
        bot = MockBot(db=db, config=config, tree=tree)

        harness = cls(db, bot)

        from bot.cogs.admin import AdminCog
        from bot.cogs.availability import AvailabilityCog
        from bot.cogs.campaigns import CampaignsCog
        from bot.cogs.games import GamesCog
        from bot.cogs.windows import WindowsCog

        harness.admin = AdminCog(bot)
        harness.availability = AvailabilityCog(bot)
        harness.games = GamesCog(bot)
        harness.campaigns = CampaignsCog(bot)
        harness.windows = WindowsCog(bot)

        from bot.cogs.tags import TagsCog

        harness.tags = TagsCog(bot)

        from bot.cogs.calendar import CalendarCog

        harness.calendar = CalendarCog(bot)

        from bot.cogs.settings import SettingsCog

        harness.settings = SettingsCog(bot)

        return harness

    def interaction(
        self,
        guild_id: int,
        user_id: int = 200,
        display_name: str = "TestUser",
        **overrides,
    ) -> MockInteraction:
        scheduling_channel = MockChannel(999, "bot-outputs")
        channels = {999: scheduling_channel}
        members = {
            user_id: MockMember(user_id, display_name, manage_guild=True),
        }
        guild = MockGuild(guild_id, channels=channels, members=members)
        inter = MockInteraction(
            guild_id=guild_id,
            user_id=user_id,
            bot=self.bot,
            guild=guild,
            channel=MockChannel(888, "commands"),
            display_name=display_name,
        )
        return inter

    def choice(self, name: str, value: str | int) -> MockChoice:
        return MockChoice(name=name, value=value)

    async def setup_guild(self, guild_id: int, **config) -> None:
        await queries.ensure_guild(self.db, guild_id)
        if config:
            await queries.update_guild_config(self.db, guild_id, **config)

    async def setup_user(self, user_id: int, timezone: str | None = None) -> None:
        await queries.ensure_user(self.db, user_id)
        if timezone:
            await queries.set_user_timezone(self.db, user_id, timezone)

    async def enable_feature(self, guild_id: int, feature: str) -> None:
        await queries.set_feature(self.db, guild_id, feature, True)
