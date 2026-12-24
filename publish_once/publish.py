"""Publishes every approved post once.

Only one request is dangerous: the one that creates the post. Uploads can be repeated, because nobody sees a
file without a post. So the program writes down that it is about to send, and only then sends. If the answer
gets lost, or the program dies, no way leads to a second request except through the question whether the post
is already up. Where the network does not answer that question, a person has to.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from publish_once.networks import CannotLook, Lost, Network, NotSent, Refused, Sent
from publish_once.store import Changed, Post, Store

EARLY = timedelta(minutes=10)  # files are uploaded before the slot, so that a problem shows up in time
PATIENCE = timedelta(hours=3)  # no post is better than one in the middle of the night
IN_VAIN = 5  # looks, before a person has to: a computer that wakes up is often online only a little later
SETTLED = timedelta(minutes=5)  # by then a request has arrived or never will, and nobody waits for it
NAP = timedelta(minutes=1)  # if writing one line down takes longer than this, the computer was asleep
CHANGED = "This changed while it was being sent. Please look whether the right text is up, and only once."


class Publisher:
    def __init__(
        self, store: Store, network: Network, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ):
        self.store, self.network, self.clock = store, network, clock
        self.steps = {"approved": self._prepare, "sending": self._dead, "unsure": self._look}
        if network.shows_posts:
            self.steps["accepted"] = self._check

    def round(self) -> None:
        """Moves every post one step on. It may be killed at any line and may run twice at the same time."""
        for post in self.store.posts(*self.steps, network=self.network.name):
            now = self.clock()
            if now < post.slot - EARLY or (post.next_at and now < post.next_at):
                continue
            try:
                self.steps[post.state](post)
            except Exception as problem:  # one broken post must not hold up the others
                logging.exception("post %s", post.id)
                self._later(post, f"Unexpected: {problem!r}")

    def _prepare(self, post: Post) -> None:
        if self.clock() > post.slot + PATIENCE:
            untouched = post.media is None and not post.tries
            why = "The program was not running." if untouched else f"Gave up after three hours. {post.note}"
            self._change(post, why, state="missed")
            return
        try:
            files = self.store.load(post)
            if post.media is None:
                if found := self._sent_before(post):
                    self._up(post, found, "It is up after all.")
                else:
                    self._change(post, "Files uploaded.", media=self.network.upload(files))
            elif not self.network.ready(post.media):
                self._later(post, "The network is still working on the files.")
            elif self.clock() >= post.slot:
                self._send(post)
        except (Refused, Changed) as no:
            self._change(post, str(no), state="failed")
        except (NotSent, Lost) as problem:
            self._later(post, str(problem), getattr(problem, "wait", None))
        except CannotLook as why:
            self._ask(post, str(why))

    def _sent_before(self, post: Post) -> Sent | None:
        """What a person has planned again may be up all the same."""
        if not post.sent_at:
            return None
        try:
            return self.network.find(post)
        except CannotLook:
            if self.network.shows_posts and not self.store.asked(post):
                raise
            return None  # the person has looked, or could have done so better than the program

    def _send(self, post: Post) -> None:
        now, tries = self.clock(), post.tries
        first = post.sent_at or now
        post = self._change(
            post, "About to send it.", state="sending", sent_at=first, next_at=now + SETTLED, tries=tries
        )
        if post is None:
            return  # another worker was faster and sends it
        try:
            if self.clock() > now + NAP:  # another worker may have taken over in the meantime
                raise NotSent("The computer was asleep.")
            sent = self.network.create(post)
        except Refused as no:
            self._change(post, str(no), state="failed")
        except NotSent as problem:
            wait = problem.wait or pause(tries)
            self._change(post, str(problem), state="approved", next_at=self.clock() + wait, tries=tries + 1)
        except Exception as problem:  # a lost answer, or one that makes no sense
            note = str(problem) if isinstance(problem, Lost) else f"Unreadable answer: {problem!r}"
            if not self._change(post, note, state="unsure", next_at=self.clock() + SETTLED):
                self._overtaken(post)
        else:
            self._up(post, sent, "The network took it.")

    def _up(self, post: Post, sent: Sent, note: str) -> None:
        if self._change(post, note, state="accepted", remote=sent.id, url=sent.url):
            return
        now = self.store.post(post.id)
        if now.version - post.version == now.tries - post.tries:  # others have only tried in vain to look
            self._up(now, sent, note)
        else:
            self._overtaken(post, sent)

    def _overtaken(self, post: Post, sent: Sent | None = None) -> None:
        """While this worker stood still, another one or a person has gone on with the post.

        So it may be up twice by now, or with an old text. Only somebody who looks can tell.
        """
        done = None
        while not done:
            now, place = self.store.post(post.id), {}
            if sent and now.remote == sent.id:
                return  # the other one has found it
            if sent and now.remote:
                note = f"It is up twice. Please delete this one: {sent.url}"
            elif sent:
                note, place = f"{CHANGED} {sent.url}", {"remote": sent.id, "url": sent.url}
            else:
                note = CHANGED
            done = self._change(now, note, state="asking", slot=now.slot or post.slot, **place)

    def _dead(self, post: Post) -> None:
        self._change(post, "The program stopped in the middle of sending.", state="unsure")

    def _look(self, post: Post) -> None:
        try:
            found = self.network.find(post)
        except CannotLook as why:
            self._ask(post, str(why))
        except (NotSent, Lost, Refused) as problem:
            self._later(post, f"Could not look: {problem}")
        else:
            if found:
                self._up(post, found, "It is up. Only the answer had got lost.")
            else:
                self._change(post, "It is not there, so it can be sent again.", state="approved")

    def _check(self, post: Post) -> None:
        try:
            seen = self.network.is_public(post)
        except (NotSent, Lost):
            seen = False
        if seen:
            self._change(post, "Seen from outside.", state="live")
        else:
            self._later(post, "A stranger does not see it yet.")

    def _later(self, post: Post, note: str, wait: timedelta | None = None) -> None:
        in_vain = post.tries >= IN_VAIN and self.clock() > post.slot + PATIENCE
        if post.state in ("unsure", "accepted") and in_vain:
            self._ask(post, note)
        else:
            wait = wait or pause(post.tries)
            self._change(post, note, next_at=self.clock() + wait, tries=post.tries + 1)

    def _ask(self, post: Post, why: str) -> None:
        self._change(post, f"{why.rstrip('.')}. Please look yourself.", state="asking")

    def _change(self, post: Post, note: str, **columns) -> Post | None:
        changed = self.store.change(post, self.clock(), note, **columns)
        if changed and (changed.state, note) != (post.state, post.note):
            logging.info("post %s %s: %s", post.id, changed.state, note)
        return changed


def pause(tries: int) -> timedelta:
    """A quarter of a minute at first, then twice as long each time, and ten minutes at most."""
    return timedelta(seconds=min(15 * 2**tries, 600))
