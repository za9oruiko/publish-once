"""When posts go out, and what an approval holds for."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from publish_once.plan import Plan
from publish_once.store import Changed

VIENNA = ZoneInfo("Europe/Vienna")


@pytest.mark.parametrize(("year", "month", "day"), [(2026, 10, 24), (2027, 3, 27)])
def test_nine_in_the_morning_stays_nine_when_the_clocks_change(shop, year, month, day):
    noon = datetime(year, month, day, 12, tzinfo=UTC)
    slots = [slot.astimezone(VIENNA) for slot in shop.plan.slots(noon, days=2)]
    assert [slot.hour for slot in slots] == [18, 9, 18, 9]
    assert len({slot.utcoffset() for slot in slots}) == 2


def test_each_approval_takes_the_next_free_slot(shop):
    slots = []
    for number in range(5):
        promised = shop.plan.free(shop.clock())
        slots.append(shop.approved(f"Post {number}").slot)
        assert slots[-1] == promised
    assert slots == list(shop.plan.slots(shop.clock(), days=3))[:5]


def test_a_slot_becomes_free_when_a_post_is_taken_back(shop):
    first, second = shop.approved("First."), shop.approved("Second.")
    shop.store.change(first, shop.clock(), "Taken back.", state="draft", slot=None)
    assert shop.approved("Third.").slot == first.slot < second.slot


@pytest.mark.parametrize("rejected", [False, True])
def test_a_post_that_failed_gives_its_slot_back(shop, rejected):
    failed = shop.approved("First.", pictures=1)
    (shop.store.folder / "files" / failed.files[0].name).write_bytes(b"another picture")
    shop.run(until=failed.slot - timedelta(minutes=5))
    assert shop.state(failed) == "failed" and shop.plan.free(shop.clock()) == failed.slot
    if rejected:
        shop.store.change(shop.store.post(failed.id), shop.clock(), "Rejected.", state="rejected")
    assert shop.approved("Second.").slot == failed.slot


def test_many_people_approve_at_once(shop):
    drafts = [shop.store.add(shop.network.name, f"Post {n}", (), shop.clock()) for n in range(20)]
    with ThreadPoolExecutor(20) as people:
        approved = list(people.map(lambda post: shop.plan.approve(post, post.hash, shop.clock()), drafts))
    assert len({post.slot for post in approved}) == 20


def test_two_people_approve_the_same_post(shop):
    draft = shop.store.add(shop.network.name, "One post.", (), shop.clock())
    first, second = (shop.plan.approve(draft, draft.hash, shop.clock()) for _ in range(2))
    assert first.state == "approved" and second is None


def test_an_approval_holds_for_what_the_person_has_seen(shop):
    draft = shop.store.add(shop.network.name, "Seen.", (), shop.clock())
    edited = shop.store.edit(draft, "Edited meanwhile.", (), shop.clock())
    with pytest.raises(Changed):
        shop.plan.approve(edited, draft.hash, shop.clock())
    assert shop.state(draft) == "draft"


def test_a_slot_that_has_begun_is_gone(build):
    shop = build()
    shop.clock.now = datetime(2026, 12, 1, 9, tzinfo=VIENNA)
    plan = Plan(shop.store, "mastodon", VIENNA, [time(9)])
    assert next(plan.slots(shop.clock(), days=2)).astimezone(VIENNA).day == 2
