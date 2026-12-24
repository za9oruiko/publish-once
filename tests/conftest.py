from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from lab.networks import Killed, Pretend
from lab.simulate import START, Clock, gotosocial, linkedin, mastodon
from publish_once.networks import Network
from publish_once.plan import Plan
from publish_once.publish import Publisher
from publish_once.store import File, Post, Store

VIENNA = ZoneInfo("Europe/Vienna")


@dataclass
class Workshop:
    """The whole program with a pretend network and a clock that can be moved."""

    store: Store
    clock: Clock
    pretend: Pretend
    network: Network

    @property
    def plan(self) -> Plan:
        return Plan(self.store, self.network.name, VIENNA, [time(9), time(18)])

    def approved(self, text: str = "Two posts a day.", pictures: int = 0) -> Post:
        files = tuple(File(self.store.keep(bytes([n]), "png"), f"Picture {n}") for n in range(pictures))
        post = self.store.add(self.network.name, text, files, self.clock())
        return self.plan.approve(post, post.hash, self.clock())

    def run(self, until: datetime | None = None, **duration: float) -> None:
        """The program works on, every half minute. When it is killed, somebody starts it again."""
        until = until or self.clock() + timedelta(**duration)
        while self.clock() <= until:
            try:
                Publisher(self.store, self.network, self.clock).round()
            except Killed:
                self.clock.forward(minutes=1)
            self.clock.forward(seconds=30)

    def state(self, post: Post) -> str:
        return self.store.post(post.id).state

    def notes(self, post: Post) -> list[str]:
        return [event["note"] for event in self.store.events(post.id)]


@pytest.fixture
def build(tmp_path):
    def built(network=mastodon, **options) -> Workshop:
        clock = Clock()
        return Workshop(Store(tmp_path, durable=False), clock, *network(clock, **options))

    return built


@pytest.fixture(params=[mastodon, gotosocial, linkedin], ids=lambda network: network.__name__)
def shop(request, build) -> Workshop:
    return build(request.param)


@pytest.fixture
def now() -> datetime:
    return START
