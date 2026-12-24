"""Notices what did not happen.

A program that only reports errors is silent on the day it does nothing at all. So this part does not wait for
errors. It compares what should be there with what is there.
"""

import logging
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

from publish_once.networks import Network
from publish_once.plan import Plan
from publish_once.store import Store

NOTICE = timedelta(hours=3)  # time enough for a person to approve something
SEEN_BY = timedelta(minutes=15)
DRY = timedelta(days=14)

WORDS = {
    "approved": "has not gone out yet",
    "sending": "has not gone out yet",
    "unsure": "may be up or not",
    "accepted": "was taken, but a stranger does not see it",
    "asking": "needs you",
    "failed": "was refused",
    "missed": "did not go out",
}


@dataclass(frozen=True)
class Problem:
    key: str  # tells one problem from another, so that each is reported once
    text: str


def problems(store: Store, plan: Plan, network: Network, now: datetime) -> Iterator[Problem]:
    unfinished = ["approved", "sending", "unsure", *(["accepted"] if network.shows_posts else [])]
    late = [post for post in store.posts(*unfinished, network=network.name) if now > post.slot + SEEN_BY]
    for post in [*store.posts("asking", "failed", "missed", network=network.name), *late]:
        time, what = post.slot.astimezone(plan.zone), WORDS[post.state]
        # A post that failed, was planned again and failed again is a new problem. So is another question.
        key = f"post {post.id} {what} {post.slot} {post.note if post.state == 'asking' else ''}"
        yield Problem(key, f"The post for {time:%d %b, %H:%M} {what}. {post.note}")

    taken = plan.taken()
    for slot in plan.slots(now, days=1):
        if slot - now < NOTICE and slot not in taken:
            yield Problem(f"slot {slot}", f"Nothing is approved for {slot.astimezone(plan.zone):%H:%M}.")

    for feed in store.feeds():
        if now - feed["new_at"] > DRY:
            why = feed["error"] or "It answers, but brings nothing."
            yield Problem(
                f"feed {feed['url']} {feed['new_at']}", f"No idea from {feed['url']} for two weeks. {why}"
            )

    yield from (Problem(text, text) for text in network.warnings(now))


def tell(store: Store, found: Iterable[Problem], send: Callable[[str], None], now: datetime) -> None:
    """Reports each problem once.

    A post is written down before it is sent, so it never goes out twice. An alarm is written down after it
    was sent, so it never gets lost.
    """
    for problem in found:
        if not store.is_told(problem.key):
            send(problem.text)
            store.told(problem.key, now)


def messenger(url: str | None) -> Callable[[str], None]:
    """Sends a line to anything that takes {"text": …}, such as Slack or Mattermost."""

    def send(text: str) -> None:
        logging.warning(text)
        if url:
            httpx.post(url, json={"text": text}, timeout=30).raise_for_status()

    return send
