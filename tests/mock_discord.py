"""Lightweight mock Discord objects for E2E cog handler testing."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field


_msg_id_counter = itertools.count(1_000_000)


class MockUser:
    def __init__(self, user_id: int, display_name: str = "TestUser") -> None:
        self.id = user_id
        self.display_name = display_name

    @property
    def mention(self) -> str:
        return f"<@{self.id}>"


class MockMember(MockUser):
    def __init__(
        self,
        user_id: int,
        display_name: str = "TestMember",
        manage_guild: bool = False,
    ) -> None:
        super().__init__(user_id, display_name)
        self.guild_permissions = _Permissions(manage_guild=manage_guild)


@dataclass
class _Permissions:
    manage_guild: bool = False


class MockMessage:
    def __init__(self, message_id: int, channel: MockChannel, **kwargs) -> None:
        self.id = message_id
        self.channel = channel
        self.kwargs = kwargs
        self._deleted = False

    async def delete(self) -> None:
        self._deleted = True

    async def pin(self) -> None:
        pass


class MockChannel:
    def __init__(self, channel_id: int, name: str = "test-channel") -> None:
        self.id = channel_id
        self.name = name
        self.sent_messages: list[MockMessage] = []
        self._messages: dict[int, MockMessage] = {}

    @property
    def mention(self) -> str:
        return f"<#{self.id}>"

    async def send(self, content: str = "", **kwargs) -> MockMessage:
        msg_id = next(_msg_id_counter)
        msg = MockMessage(msg_id, self, content=content, **kwargs)
        self.sent_messages.append(msg)
        self._messages[msg_id] = msg
        return msg

    async def fetch_message(self, message_id: int) -> MockMessage:
        if message_id in self._messages:
            return self._messages[message_id]
        raise Exception(f"Message {message_id} not found")


class MockGuild:
    def __init__(
        self,
        guild_id: int,
        channels: dict[int, MockChannel] | None = None,
        members: dict[int, MockMember] | None = None,
    ) -> None:
        self.id = guild_id
        self._channels = channels or {}
        self._members = members or {}

    def get_channel(self, channel_id: int) -> MockChannel | None:
        return self._channels.get(channel_id)

    def get_member(self, user_id: int) -> MockMember | None:
        return self._members.get(user_id)

    async def fetch_member(self, user_id: int) -> MockMember:
        m = self._members.get(user_id)
        if m:
            return m
        raise Exception(f"Member {user_id} not found")

    async def fetch_scheduled_event(self, event_id: int):
        raise Exception("Not found")


class MockResponse:
    def __init__(self) -> None:
        self.last_send: dict = {}
        self.last_edit: dict = {}
        self.last_modal = None
        self.deferred: bool = False
        self._done: bool = False

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, content: str = "", **kwargs) -> None:
        if self._done:
            raise RuntimeError("InteractionResponded: response already sent")
        self.last_send = {"content": content, **kwargs}
        self._done = True

    async def defer(self, **kwargs) -> None:
        if self._done:
            raise RuntimeError("InteractionResponded: response already sent")
        self.deferred = True
        self._done = True

    async def edit_message(self, **kwargs) -> None:
        self.last_edit = kwargs
        self._done = True

    async def send_modal(self, modal) -> None:
        if self._done:
            raise RuntimeError("InteractionResponded: response already sent")
        self.last_modal = modal
        self._done = True


class MockFollowup:
    def __init__(self, channel: MockChannel | None = None) -> None:
        self.sends: list[dict] = []
        self._channel = channel or MockChannel(999, "followup")

    async def send(self, content: str = "", **kwargs) -> MockMessage | None:
        entry = {"content": content, **kwargs}
        self.sends.append(entry)
        if kwargs.get("wait"):
            msg_id = next(_msg_id_counter)
            return MockMessage(msg_id, self._channel, content=content, **kwargs)
        return None


class MockInteraction:
    def __init__(
        self,
        guild_id: int,
        user_id: int,
        bot=None,
        guild: MockGuild | None = None,
        channel: MockChannel | None = None,
        display_name: str = "TestUser",
    ) -> None:
        self.guild_id = guild_id
        self.user = MockUser(user_id, display_name)
        self.client = bot
        self.response = MockResponse()
        self.channel = channel or MockChannel(999, "commands")
        self.followup = MockFollowup(channel=self.channel)
        self.guild = guild or MockGuild(guild_id, {self.channel.id: self.channel})


@dataclass
class MockChoice:
    name: str
    value: str | int


class MockAttachment:
    def __init__(self, filename: str, data: bytes) -> None:
        self.filename = filename
        self.data = data

    async def read(self) -> bytes:
        return self.data
