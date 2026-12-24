"""One approved post, everything that can go wrong with it, and what readers see in the end."""

import itertools
import random
from contextlib import suppress
from datetime import timedelta

import httpx
import pytest

from lab.loops import try_once, try_three_times
from lab.networks import Answer, Killed, Trouble
from lab.simulate import Clock, careful, gotosocial, linkedin, mastodon
from publish_once.networks import Lost
from publish_once.publish import Publisher
from publish_once.store import Store
from publish_once.watch import problems

CREATES = ("POST /api/v1/statuses", "POST /rest/posts")
POSTED = {
    Trouble.ANSWER_LOST,
    Trouble.LANDS_LATE,
    Trouble.ERROR_AFTER,
    Trouble.NONSENSE,
    Trouble.KILLED_AFTER,
}
UNCLEAR = POSTED | {Trouble.REQUEST_LOST, Trouble.ERROR_BEFORE, Trouble.KILLED_BEFORE}


def test_a_post_goes_out_in_its_slot(shop):
    post = shop.approved(pictures=2)
    shop.run(until=post.slot - timedelta(minutes=1))
    assert shop.pretend.files and not shop.pretend.posts()  # uploaded early, but not a minute too early
    shop.run(minutes=5)
    assert [seen.text for seen in shop.pretend.posts()] == [post.text]
    assert shop.state(post) == ("live" if shop.network.shows_posts else "accepted")


@pytest.mark.parametrize("trouble", Trouble)
def test_after_any_trouble_readers_see_one_post(shop, trouble):
    post = shop.approved()
    shop.pretend.trouble.append(trouble)
    shop.run(until=post.slot + timedelta(minutes=20))
    if shop.network.shows_posts or trouble not in UNCLEAR:
        assert len(shop.pretend.posts()) == 1
        assert shop.state(post) in ("live", "accepted")
    else:  # LinkedIn does not say whether the post is up, so the program stops and asks
        assert len(shop.pretend.posts()) == (trouble in POSTED)
        assert shop.state(post) == "asking"
        assert sum(request in CREATES for request in shop.pretend.requests) <= 1


def test_the_usual_loop_posts_twice_or_reports_nonsense(build):
    shop = build(gotosocial)
    shop.pretend.trouble.extend([Trouble.ANSWER_LOST])
    assert try_three_times(shop.network, shop.approved("Tried three times.")) == "published"
    assert len(shop.pretend.posts()) == 2
    shop.pretend.trouble.extend([Trouble.ANSWER_LOST])
    assert try_once(shop.network, shop.approved("Tried once.")) == "failed"
    assert len(shop.pretend.posts()) == 3  # it is up all the same


def test_two_workers_at_the_same_moment_send_one_request(shop):
    post = shop.approved()
    shop.clock.now = post.slot
    Publisher(shop.store, shop.network, shop.clock).round()  # uploads
    first, second = (Publisher(shop.store, shop.network, shop.clock) for _ in range(2))
    stale = shop.store.post(post.id)
    first._send(stale)
    second._send(stale)
    assert sum(request in CREATES for request in shop.pretend.requests) == 1


def test_a_worker_that_wakes_up_late_does_not_send(shop):
    """The computer goes to sleep after the line is written down and before the request."""
    post = shop.approved()
    shop.clock.now = post.slot
    Publisher(shop.store, shop.network, shop.clock).round()  # uploads
    sleeper = Publisher(shop.store, shop.network, shop.clock)
    change = sleeper._change

    def fall_asleep(*what, **columns):
        changed = change(*what, **columns)
        if columns.get("state") == "sending":
            shop.run(minutes=20)
        return changed

    sleeper._change = fall_asleep
    sleeper.round()
    shop.run(minutes=20)
    if shop.network.shows_posts:
        assert shop.state(post) == "live"
        assert len(shop.pretend.posts()) == 1
    else:
        assert shop.state(post) == "asking"
        assert not shop.pretend.posts()


@pytest.mark.parametrize(("network", "copies"), [(mastodon, 1), (gotosocial, 2)])
def test_what_nobody_can_prevent_is_at_least_said(build, network, copies):
    """The program freezes in the middle of the request itself, and another one takes over."""
    shop = build(network)
    post = shop.approved()
    shop.clock.now = post.slot
    Publisher(shop.store, shop.network, shop.clock).round()
    frozen = iter([True])
    shop.pretend.during = lambda: next(frozen, False) and shop.run(minutes=20)
    Publisher(shop.store, shop.network, shop.clock).round()
    assert len(shop.pretend.posts()) == copies
    if copies == 1:
        assert shop.state(post) == "live"
    else:
        assert shop.state(post) == "asking"
        assert "It is up twice. Please delete this one: https://social.example/@robin/2" in shop.notes(post)


def send_and_stand_still(shop, post, meanwhile, trouble):
    """The program notes that it is about to send, and stands still. Its request goes out only afterwards."""
    shop.clock.now = post.slot
    Publisher(shop.store, shop.network, shop.clock).round()
    create, first = shop.network.create, iter([True])

    def slow(post):
        if next(first, False):
            meanwhile()
            shop.pretend.trouble.append(trouble)
        return create(post)

    shop.network.create = slow
    Publisher(shop.store, shop.network, shop.clock).round()


@pytest.mark.parametrize("trouble", [None, Trouble.ANSWER_LOST])
@pytest.mark.parametrize("minutes", [4, 5, 5.5, 6, 6.5, 30, 200])
def test_a_program_that_stands_still_in_the_middle_of_sending(shop, minutes, trouble):
    """After five minutes a second one takes over. If two posts are up in the end, somebody is told."""
    post = shop.approved()
    send_and_stand_still(shop, post, lambda: shop.run(minutes=minutes), trouble)
    shop.run(minutes=10)
    known, up = shop.store.post(post.id), [seen.id for seen in shop.pretend.posts()]
    assert known.state in ("asking", "live" if shop.network.shows_posts else "accepted")
    if known.state != "asking":
        assert up == [known.remote]
    else:
        assert minutes >= 5 or trouble and not shop.network.shows_posts
    if len(up) == 2 and not trouble:
        assert known.note == f"It is up twice. Please delete this one: https://social.example/@robin/{up[0]}"


@pytest.mark.parametrize("trouble", [None, Trouble.ANSWER_LOST])
@pytest.mark.parametrize("what", ["taken back", "rejected", "corrected", "sent again"])
def test_what_happens_to_a_post_while_it_is_being_sent(build, what, trouble):
    """It may be up twice then, or with the old text. The program cannot tell, so it says so."""
    shop = build(gotosocial)
    post = shop.approved("Exports rose by 51%.")

    def meanwhile():
        shop.run(minutes=5.5)  # a second program has not found the post, and is going to send it again
        if what == "sent again":
            shop.pretend.trouble.append(Trouble.ANSWER_LOST)
            return shop.run(minutes=0.5)
        now = shop.store.post(post.id)
        now = shop.store.change(now, shop.clock(), "Taken back.", state="draft", slot=None, media=None)
        if what == "rejected":
            shop.store.change(now, shop.clock(), "Rejected.", state="rejected")
        if what == "corrected":
            now = shop.store.edit(now, "Exports rose by 15%.", (), shop.clock())
            shop.plan.approve(now, now.hash, shop.clock())

    send_and_stand_still(shop, post, meanwhile, trouble)
    copies = len(shop.pretend.posts())
    assert copies == 1 + (what == "sent again")
    known, now = shop.store.post(post.id), shop.clock()
    assert known.state == "asking" and known.slot and known.note.startswith("This changed while it was")
    assert trouble or known.url == f"https://social.example/@robin/{copies}" and known.url in known.note
    assert known.note in " ".join(found.text for found in problems(shop.store, shop.plan, shop.network, now))


@pytest.mark.parametrize("sends", [False, True])
def test_two_programs_look_at_the_same_time(build, monkeypatch, sends):
    """The one is slow and finds the post. Meanwhile the other gets no answer, or finds nothing and sends."""
    shop = build(gotosocial)
    post = shop.approved()
    shop.pretend.trouble.append(Trouble.ANSWER_LOST)
    shop.run(until=post.slot + timedelta(minutes=4.5))
    assert shop.state(post) == "unsure"
    find = shop.network.find

    def nothing(post):
        if not sends:
            raise Lost("The answer got lost.")

    def slow(post):
        found = find(post)
        with monkeypatch.context() as patch:
            patch.setattr(shop.network, "find", nothing)
            shop.pretend.trouble.append(Trouble.ANSWER_LOST if sends else None)
            for _ in range(1 + sends):
                Publisher(shop.store, shop.network, shop.clock).round()
        return found

    monkeypatch.setattr(shop.network, "find", slow)
    Publisher(shop.store, shop.network, shop.clock).round()
    assert shop.state(post) == ("asking" if sends else "accepted")
    assert len(shop.pretend.posts()) == 1 + sends


@pytest.mark.parametrize("trouble", [Trouble.ANSWER_LOST, None])
def test_a_computer_that_wakes_up_before_its_network(build, trouble):
    """It has slept for a night since it sent the post. That the first looks fail is no reason to ask."""
    shop = build(gotosocial)
    post = shop.approved()
    shop.run(until=post.slot - timedelta(minutes=1))
    shop.pretend.trouble.append(trouble)
    shop.clock.now = post.slot
    Publisher(shop.store, shop.network, shop.clock).round()
    assert shop.state(post) == ("unsure" if trouble else "accepted")
    shop.clock.forward(hours=10)
    looks = itertools.count()
    shop.pretend.bumpy = lambda: next(looks) < 4
    shop.run(hours=1)
    assert shop.state(post) == "live" and len(shop.pretend.posts()) == 1


@pytest.mark.parametrize("place", ["files", "post"])
def test_a_network_that_asks_for_a_pause_gets_it(shop, place):
    post, paused, after = shop.approved(pictures=1), [], []
    answer = shop.pretend.answer

    def busy(request):
        if not paused and (place == "files" or f"{request.method} {request.url.path}" in CREATES):
            paused.append(shop.clock())
            return httpx.Response(429, headers={"Retry-After": "900"})
        if paused:
            after.append(shop.clock())
        return answer(request)

    shop.pretend.answer = busy
    shop.run(until=post.slot + timedelta(minutes=30))
    assert min(after) - paused[0] >= timedelta(minutes=15)
    assert len(shop.pretend.posts()) == 1


def test_no_connection(shop):
    """It tries less and less often, and gives up before the middle of the night."""
    post = shop.approved()

    def dead(request):
        raise httpx.ConnectError("no line")

    answer, shop.pretend.answer = shop.pretend.answer, dead
    shop.run(until=post.slot + timedelta(hours=4))
    assert shop.state(post) == "missed"
    assert "Gave up after three hours. No connection" in shop.notes(post)[-1]
    assert 15 < len(shop.pretend.requests) < 40
    shop.pretend.answer = answer
    again = shop.plan.again(shop.store.post(post.id), shop.clock())
    shop.run(until=again.slot + timedelta(minutes=5))
    assert len(shop.pretend.posts()) == 1


def test_a_network_that_says_no_and_posts_all_the_same(build):
    shop = build(gotosocial)
    post, publish = shop.approved(), shop.pretend._publish

    def confused(*order):
        publish(*order)
        raise Answer(422, {"error": "Validation failed"})

    shop.pretend._publish = confused
    shop.run(until=post.slot + timedelta(minutes=5))
    assert shop.state(post) == "failed"
    shop.pretend._publish = publish
    again = shop.plan.again(shop.store.post(post.id), shop.clock())
    shop.run(until=again.slot - timedelta(minutes=5))
    assert "It is up after all." in shop.notes(post)
    assert not list(problems(shop.store, shop.plan, shop.network, shop.clock()))  # its slot is not empty
    shop.run(minutes=10)
    assert shop.state(post) == "live" and len(shop.pretend.posts()) == 1


def test_a_network_that_says_no_posts_all_the_same_and_changes_a_sign(build):
    """Is this ours? The program does not guess, it asks. The answer counts until the post is sent again."""
    shop = build(gotosocial)
    post, publish = shop.approved("Solar's share rose."), shop.pretend._publish

    def confused(text, *order):
        publish(text.replace("'", "\u2019"), *order)
        raise Answer(422, {"error": "Validation failed"})

    shop.pretend._publish = confused
    shop.run(until=post.slot + timedelta(minutes=5))
    for state, copies in (("asking", 1), ("failed", 2), ("asking", 2)):
        again = shop.plan.again(shop.store.post(post.id), shop.clock())
        shop.run(until=again.slot + timedelta(minutes=5))
        assert shop.state(post) == state and len(shop.pretend.posts()) == copies


def test_a_request_that_is_four_minutes_late_after_three_hours_of_trouble(build):
    shop = build(gotosocial)
    post = shop.approved()
    shop.pretend.late_by = timedelta(minutes=4)
    shop.pretend.trouble.append(Trouble.LANDS_LATE)
    shop.clock.now = post.slot + timedelta(hours=2, minutes=59)
    shop.run(minutes=20)
    assert shop.state(post) == "live" and len(shop.pretend.posts()) == 1


def test_a_stuck_file_does_not_hold_the_post_back_for_ever(shop):
    shop.pretend.works_on_files = timedelta(minutes=25)
    post = shop.approved(pictures=1)
    shop.run(until=post.slot + timedelta(minutes=30))
    assert len(shop.pretend.posts()) == 1
    assert len(shop.pretend.files) == 1  # it waited for the same file and did not upload it again


def test_a_failed_upload_is_repeated(shop):
    fails = iter([True, True])
    shop.pretend.bumpy = lambda: next(fails, False)
    post = shop.approved(pictures=1)
    shop.run(until=post.slot + timedelta(minutes=5))
    assert len(shop.pretend.posts()) == 1


def test_no_post_in_the_middle_of_the_night(shop):
    post = shop.approved()
    shop.clock.now = post.slot + timedelta(hours=4)
    shop.run(minutes=5)
    assert shop.state(post) == "missed"
    assert shop.notes(post)[-1] == "The program was not running."
    assert not shop.pretend.posts()


@pytest.mark.parametrize("silent", [False, True])
def test_what_a_stranger_cannot_see_is_not_called_live(build, silent):
    """Whether the network hides the post or does not answer at all."""
    shop = build(mastodon, hides_for=timedelta(minutes=0 if silent else 40))
    post = shop.approved()
    if silent:
        shop.pretend.bumpy = lambda: timedelta(0) <= shop.clock() - post.slot < timedelta(minutes=40)
    shop.run(until=post.slot + timedelta(minutes=30))
    assert shop.state(post) == "accepted"
    shop.run(minutes=30)
    assert shop.state(post) == "live"


def test_posts_that_strangers_never_see(build):
    """A login page is not the post. After three hours a person has to look, and the other posts go on."""
    shop = build(mastodon, wants_login=True)
    posts = [shop.approved(f"Post {number}") for number in range(3)]
    for hours, state in ((0.5, "accepted"), (2.9, "accepted"), (3.2, "asking")):
        shop.run(until=posts[0].slot + timedelta(hours=hours))
        assert shop.state(posts[0]) == state
    shop.run(until=posts[2].slot + timedelta(days=2))
    assert len(shop.pretend.posts()) == 3
    assert [shop.state(post) for post in posts] == ["asking"] * 3


def test_nobody_can_look(build):
    """The key to the account has run out in the worst moment."""
    shop = build(mastodon)
    post = shop.approved()
    shop.pretend.trouble.append(Trouble.ANSWER_LOST)
    shop.run(until=post.slot + timedelta(minutes=1))
    answer = shop.pretend.answer
    shop.pretend.answer = lambda request: httpx.Response(401, json={"error": "expired"})
    shop.run(hours=2)
    assert shop.state(post) == "unsure" and "Could not look: HTTP 401: expired" in shop.notes(post)
    shop.pretend.answer = answer
    shop.run(minutes=15)
    assert shop.state(post) == "live" and len(shop.pretend.posts()) == 1


def test_only_what_was_approved_goes_out(shop):
    text, picture = shop.approved("Approved.", pictures=1), shop.approved("Also approved.", pictures=2)
    shop.store.db.execute("update posts set text = 'Not approved.' where id = ?", [text.id])
    (shop.store.folder / "files" / picture.files[1].name).write_bytes(b"another picture")
    shop.run(until=picture.slot + timedelta(minutes=5))
    assert [shop.state(post) for post in (text, picture)] == ["failed", "failed"]
    assert "changed after the approval" in shop.notes(text)[-1]
    assert not shop.pretend.posts()


def test_linkedin_has_retired_the_version(build):
    """July 2026: thirteen mornings without a post, until somebody noticed."""
    shop = build(linkedin, retired="202611")
    post = shop.approved(pictures=1)
    shop.run(until=post.slot + timedelta(minutes=5))
    assert shop.state(post) == "failed"
    assert "Requested version 20261101 is not active" in shop.notes(post)[-1]


def test_linkedin_names_the_first_post_when_it_refuses_a_twin(build):
    shop = build(linkedin)
    post = shop.approved()
    shop.pretend.trouble.append(Trouble.ANSWER_LOST)
    shop.run(until=post.slot + timedelta(minutes=10))
    again = shop.plan.again(shop.store.post(post.id), shop.clock())  # the person has overlooked it
    shop.run(until=again.slot + timedelta(minutes=5))
    assert len(shop.pretend.posts()) == 1
    assert shop.store.post(post.id).remote == shop.pretend.posts()[0].id


def test_a_crash_in_the_program_itself_does_not_stop_the_other_posts(shop, monkeypatch):
    broken, fine = shop.approved("Broken."), shop.approved("Fine.")
    upload = shop.store.load
    monkeypatch.setattr(shop.store, "load", lambda post: 1 / 0 if post.id == broken.id else upload(post))
    shop.run(until=fine.slot + timedelta(minutes=5))
    assert [seen.text for seen in shop.pretend.posts()] == ["Fine."]
    assert shop.state(broken) == "missed" and "ZeroDivisionError" in shop.notes(broken)[-1]


class Restless(Store):
    """A store whose user is interrupted, or falls asleep, each time before something is written down."""

    def __init__(self, folder, interrupt):
        super().__init__(folder, durable=False)
        self.interrupt = interrupt

    def change(self, *what, **columns):
        self.interrupt()
        return super().change(*what, **columns)


@pytest.mark.parametrize("second_worker", [False, True])
@pytest.mark.parametrize("network", [mastodon, gotosocial, linkedin])
def test_every_sequence_of_three_troubles(tmp_path, network, second_worker):
    """The second worker gets its turn between any two steps of the first, which may sleep meanwhile."""
    clock, chance, sent = Clock(), random.Random(1), {"first": 0, "second": 0}
    pretend, sender = network(clock)
    second = Publisher(Store(tmp_path, durable=False), sender, clock)
    working = "first"

    def count():
        sent[working] += 1

    def interrupt():
        nonlocal working
        if not second_worker or working == "second" or chance.random() < 0.5:
            return
        working = "second"
        for _ in range(chance.choice([1, 1, 1, 3, 30])):  # half a minute each
            with suppress(Killed):
                second.round()
            clock.forward(seconds=30)
        working = "first"

    pretend.during, store = count, Restless(tmp_path, interrupt)
    sequences = list(itertools.product([None, *Trouble], repeat=3))
    assert len(sequences) == 1331
    for number, troubles in enumerate(sequences):
        post = store.add(sender.name, f"Post {number}", (), clock())
        pretend.trouble.clear()
        pretend.trouble.extend(troubles)
        says = careful(pretend, sender, store, clock, post)
        copies = sum(seen.text == post.text for seen in pretend.posts()[:5])
        assert (copies, says.split()[0]) == (1, "published"), troubles
    assert sent["first"] > 500 and (sent["second"] > 500) == second_worker
