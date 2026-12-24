"""Sends thousands of posts through networks that go wrong on purpose, and counts what readers see."""

import random
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime, time, timedelta
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

from lab.loops import try_once, try_three_times
from lab.networks import Killed, Pretend, PretendLinkedIn, PretendMastodon, Trouble
from publish_once.networks import Network
from publish_once.networks.linkedin import LinkedIn
from publish_once.networks.mastodon import Mastodon
from publish_once.plan import Plan
from publish_once.publish import Publisher
from publish_once.store import Post, Store

START = datetime(2026, 12, 1, 6, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime = START):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def forward(self, **time: float) -> None:
        self.now += timedelta(**time)


def mastodon(clock: Clock, **options) -> tuple[Pretend, Network]:
    pretend = PretendMastodon(clock, **options)
    return pretend, Mastodon("https://social.example", "secret", pretend.transport)


def gotosocial(clock: Clock) -> tuple[Pretend, Network]:
    return mastodon(clock, knows_keys=False)


def linkedin(clock: Clock, **options) -> tuple[Pretend, Network]:
    pretend = PretendLinkedIn(clock, **options)
    return pretend, LinkedIn("secret", "urn:li:person:1", pretend.transport)


def plain(loop: Callable, pretend: Pretend, network: Network, store: Store, clock: Clock, post: Post) -> str:
    try:
        says = loop(network, post)
    except Killed:
        says = "failed"  # the run ends with an error, and that is all anybody sees
    clock.forward(minutes=10)
    return says


def careful(pretend: Pretend, network: Network, store: Store, clock: Clock, post: Post) -> str:
    plan = Plan(store, network.name, ZoneInfo("Europe/Vienna"), [time(9), time(18)])
    post = plan.approve(post, post.hash, clock())
    clock.now, asked = post.slot, False
    done = {"live", "failed", "missed"} | (set() if network.shows_posts else {"accepted"})
    while (post := store.post(post.id)).state not in done:
        if post.state == "asking":  # a person opens the profile and looks
            asked = True
            if any(seen.text == post.text for seen in pretend.posts()):
                store.change(post, clock(), "A person found it.", state="live")
            else:
                clock.now = plan.again(post, clock()).slot
        try:
            Publisher(store, network, clock).round()
        except Killed:
            clock.forward(minutes=1)  # somebody starts the program again
        clock.forward(seconds=30)
    says = "published" if post.state in ("live", "accepted") else "failed"
    return f"{says} after asking" if asked else says


def run(network: Callable, way: Callable, posts: int, share: float, seed: int) -> Counter:
    """`share` is how many of all requests run into trouble."""
    chance, clock, counted = random.Random(seed), Clock(), Counter()
    pretend, sender = network(clock)
    pretend.bumpy = lambda: chance.random() < share
    with tempfile.TemporaryDirectory() as folder:
        store = Store(folder, durable=False)
        for number in range(posts):
            post = store.add(sender.name, f"Post {number}", (), clock())
            pretend.late_by = timedelta(seconds=chance.randint(30, 240))
            pretend.trouble.clear()
            pretend.trouble.extend(
                chance.choice(list(Trouble)) if chance.random() < share else None for _ in range(9)
            )
            says = way(pretend, sender, store, clock, post)
            copies = sum(seen.text == post.text for seen in pretend.posts()[:9])
            counted["posts"] += 1
            counted["twice"] += copies > 1
            counted["missing"] += copies == 0
            counted["wrong"] += ("published" in says) != (copies > 0)
            counted["asked"] += "asking" in says
    return counted


NETWORKS = {"GoToSocial": gotosocial, "Mastodon": mastodon, "LinkedIn": linkedin}
WAYS = {
    "Try once": partial(plain, try_once),
    "Try three times": partial(plain, try_three_times),
    "publish-once": careful,
}


def everything(posts: int = 10_000, share: float = 0.5, seed: int = 1) -> dict[tuple[str, str], Counter]:
    pairs = [(network, way) for network in NETWORKS for way in WAYS]
    with ProcessPoolExecutor() as workers:
        jobs = [workers.submit(run, NETWORKS[one], WAYS[two], posts, share, seed) for one, two in pairs]
        return dict(zip(pairs, (job.result() for job in jobs), strict=True))


def table(counts: dict[tuple[str, str], Counter]) -> str:
    lines = ["| | | twice | not up | reported wrongly | asked a person |", "|---|---|--:|--:|--:|--:|"]
    for (network, way), counted in counts.items():
        numbers = " | ".join(f"{counted[name]:,}" for name in ("twice", "missing", "wrong", "asked"))
        lines.append(f"| {network if way == 'Try once' else ''} | {way} | {numbers} |")
    return "\n".join(lines)


def main() -> None:
    """Prints the table of docs/how-it-works.md. With --check, it has to stand there already."""
    now = table(everything())
    print(now)
    if "--check" in sys.argv and now not in Path("docs/how-it-works.md").read_text():
        sys.exit("docs/how-it-works.md shows other numbers.")


if __name__ == "__main__":
    main()
