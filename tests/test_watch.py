"""The alarms: what should be there and is not."""

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from lab.networks import Trouble
from lab.simulate import linkedin, mastodon
from publish_once.watch import messenger, problems, tell


def alarms(shop) -> list[str]:
    return [found.text for found in problems(shop.store, shop.plan, shop.network, shop.clock())]


def test_silence_when_all_is_well(build):
    shop = build()
    post = shop.approved()
    shop.approved("The next one.")
    shop.run(until=post.slot + timedelta(minutes=5))
    assert alarms(shop) == []


def test_nothing_is_approved_for_this_evening(build):
    shop = build()
    morning = shop.approved()
    shop.clock.now = morning.slot + timedelta(hours=5)
    assert not [text for text in alarms(shop) if "Nothing is approved" in text]
    shop.clock.forward(hours=2)
    assert "Nothing is approved for 18:00." in alarms(shop)


def test_the_thirteen_mornings_of_july(build):
    """LinkedIn refuses every carousel. The person hears about it the first time, not after two weeks."""
    shop = build(linkedin, retired="202611")
    post = shop.approved()
    shop.run(until=post.slot + timedelta(minutes=1))
    [alarm] = [text for text in alarms(shop) if "refused" in text]
    assert alarm.startswith("The post for 01 Dec, 09:00 was refused.") and "is not active" in alarm


def test_the_program_was_not_running(build):
    shop = build()
    post = shop.approved()
    shop.clock.now = post.slot + timedelta(hours=4)
    shop.run(minutes=1)
    assert "The post for 01 Dec, 09:00 did not go out. The program was not running." in alarms(shop)


def test_a_post_that_strangers_do_not_see(build):
    shop = build(mastodon, wants_login=True)
    post = shop.approved()
    shop.run(until=post.slot + timedelta(minutes=10))
    assert not [text for text in alarms(shop) if "stranger" in text]
    shop.run(minutes=10)
    assert [text for text in alarms(shop) if "a stranger does not see it" in text]


def test_a_question_that_only_a_person_can_answer(build):
    shop = build(linkedin)
    post = shop.approved()
    shop.pretend.trouble.append(Trouble.ANSWER_LOST)
    shop.run(until=post.slot + timedelta(minutes=5))
    assert [text for text in alarms(shop) if "needs you" in text and "Please look yourself" in text]


def test_a_post_that_may_be_up_or_not(build):
    """The answer got lost, and the network does not say what it has posted either."""
    shop = build()
    post = shop.approved()
    shop.pretend.trouble.append(Trouble.ANSWER_LOST)
    shop.pretend.bumpy = lambda: True
    shop.run(until=post.slot + timedelta(minutes=16))
    [alarm] = [text for text in alarms(shop) if "01 Dec, 09:00" in text]
    assert alarm.startswith("The post for 01 Dec, 09:00 may be up or not. Could not look: ")


def test_a_second_question_about_the_same_post(build):
    shop, told = build(linkedin), []
    post = shop.approved()
    shop.pretend.trouble.append(Trouble.ANSWER_LOST)
    shop.run(until=post.slot + timedelta(minutes=5))
    for note in ("A person found it.", "It is up twice."):
        tell(
            shop.store, problems(shop.store, shop.plan, shop.network, shop.clock()), told.append, shop.clock()
        )
        state = "live" if "found" in note else "asking"
        shop.store.change(shop.store.post(post.id), shop.clock(), note, state=state)
    tell(shop.store, problems(shop.store, shop.plan, shop.network, shop.clock()), told.append, shop.clock())
    assert len([text for text in told if "needs you" in text]) == 2


def test_a_post_that_is_late_is_told_once(build):
    """The network is down. That is nobody's mistake, and still the person has to know."""
    shop, told = build(), []
    post = shop.approved()
    shop.pretend.trouble.extend([Trouble.NO_CONNECTION] * 99)
    for minutes in range(60):
        shop.run(until=post.slot + timedelta(minutes=minutes))
        tell(
            shop.store, problems(shop.store, shop.plan, shop.network, shop.clock()), told.append, shop.clock()
        )
        if minutes == 14:
            assert not [text for text in told if "01 Dec, 09:00" in text]
    [alarm] = [text for text in told if "01 Dec, 09:00" in text]
    assert alarm == "The post for 01 Dec, 09:00 has not gone out yet. No connection to the network."


@pytest.mark.parametrize("error", [None, "HTTP 401"])
def test_a_source_that_has_dried_up(build, error):
    """A collector with an expired key looks exactly like a quiet week."""
    shop, url = build(), "https://example.org/feed"
    shop.store.feed_answered(url, shop.clock(), 3, None)
    shop.clock.forward(days=13)
    shop.store.feed_answered(url, shop.clock(), 0, error)
    assert not [text for text in alarms(shop) if url in text]
    shop.clock.forward(days=2)
    shop.store.feed_answered(url, shop.clock(), 0, error)
    [alarm] = [text for text in alarms(shop) if url in text]
    assert (error or "brings nothing") in alarm
    shop.store.feed_answered(url, shop.clock(), 1, None)
    assert not [text for text in alarms(shop) if url in text]


def test_linkedin_is_going_to_retire_the_version(build):
    shop = build(linkedin)
    for day, warned in ((datetime(2027, 8, 31, tzinfo=UTC), False), (datetime(2027, 9, 1, tzinfo=UTC), True)):
        shop.clock.now = day
        assert bool([text for text in alarms(shop) if "in 2 months" in text]) == warned


def test_an_alarm_that_was_not_taken_is_sent_again(build, monkeypatch):
    """The chat is there, but it answers with an error."""
    shop, sent, answers = build(), [], iter([500, 200])

    def post(url: str, json: dict, timeout: int) -> httpx.Response:
        sent.append(json["text"])
        return httpx.Response(next(answers), request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    send = messenger("https://chat.example/hook")
    for refused in (True, False, False):
        found = problems(shop.store, shop.plan, shop.network, shop.clock())
        with pytest.raises(httpx.HTTPStatusError) if refused else nullcontext():
            tell(shop.store, found, send, shop.clock())
    assert sent == ["Nothing is approved for 09:00."] * 2


def test_every_problem_is_told_once_and_no_problem_gets_lost(build):
    shop, told = build(), []
    lines_dead = iter([True])

    def send(text: str) -> None:
        if next(lines_dead, False):
            raise ConnectionError
        told.append(text)

    def round_() -> None:
        found = problems(shop.store, shop.plan, shop.network, shop.clock())
        tell(shop.store, found, send, shop.clock())

    with pytest.raises(ConnectionError):
        round_()
    assert not told
    for _ in range(3):
        round_()
    assert told == ["Nothing is approved for 09:00."]


def test_a_post_that_fails_again_is_a_new_problem(build):
    shop, told = build(linkedin, retired="202611"), []
    post = shop.approved()
    for _ in range(2):
        shop.run(until=post.slot + timedelta(minutes=1))
        found = problems(shop.store, shop.plan, shop.network, shop.clock())
        tell(shop.store, found, told.append, shop.clock())
        post = shop.plan.again(shop.store.post(post.id), shop.clock())
    assert len([text for text in told if "refused" in text]) == 2
