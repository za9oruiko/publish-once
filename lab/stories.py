"""Records what goes over the line when something goes wrong, for the page that shows it.

Nothing in it is written by hand. The usual loop and the program itself run against the pretend networks, and
somebody listens in between.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import httpx

from lab.loops import try_three_times
from lab.networks import Killed, Trouble
from lab.simulate import Clock, gotosocial, linkedin, mastodon
from publish_once.publish import Publisher
from publish_once.store import Post, Store

VIENNA = ZoneInfo("Europe/Vienna")
NINE = datetime(2026, 12, 1, 9, tzinfo=VIENNA)
NETWORKS = {"GoToSocial": gotosocial, "Mastodon": mastodon, "LinkedIn": linkedin}
QUESTIONS = {
    "POST /api/v1/statuses": "Create the post",
    "POST /rest/posts": "Create the post",
    "GET /api/v1/accounts/7/statuses": "What have I posted?",
    "GET /@robin/1": "What does a stranger see?",
}


class Diary(Store):
    """A store that also reads aloud what it writes down."""

    def __init__(self, folder: Path | str, listener: Callable[[str, str], None]):
        super().__init__(folder, durable=False)
        self.listener = listener

    def _log(self, db, post, at, state, note):
        super()._log(db, post, at, state, note)
        self.listener(state, note)


class Story:
    def __init__(self, network: Callable, trouble: Trouble | None):
        self.steps: list[dict] = []
        self.clock = Clock(NINE)
        self.pretend, self.network = network(self.clock)
        self.pretend.trouble.append(trouble)
        self.answer, self.pretend.transport.handler = self.pretend.transport.handler, self.listen

    def step(self, kind: str, **what) -> dict:
        time = f"{self.clock():%H:%M:%S}"
        self.steps.append({"at": time, "kind": kind, "posts": len(self.pretend.up)} | what)
        return self.steps[-1]

    def land(self) -> None:
        """Whatever was still on its way."""
        before = len(self.pretend.up)
        if len(self.pretend.posts()) > before:
            self.step("late", text="The first request arrives after all")

    def listen(self, request: httpx.Request) -> httpx.Response:
        question = QUESTIONS.get(f"{request.method} {request.url.path}")
        if not question:
            return self.answer(request)
        self.land()
        before = len(self.pretend.up)
        step = self.step("request", text=question, arrived=True, answer=None)
        try:
            reply = self.answer(request)
        except (httpx.HTTPError, Killed) as problem:
            step.update(arrived=len(self.pretend.up) > before, posts=len(self.pretend.up))
            if isinstance(problem, httpx.ReadTimeout):
                self.clock.forward(seconds=30)  # so long it waits for an answer
            if isinstance(problem, Killed):
                self.step("dies", text="The program dies")
            raise
        step.update(answer=words(question, reply), posts=len(self.pretend.up))
        return reply

    def told(self, says: str) -> dict:
        return {"steps": self.steps, "says": says, "copies": len(self.pretend.up)}


def words(question: str, reply: httpx.Response) -> str:
    known = {422: "You have that one already", 429: "Too many requests", 502: "Bad gateway", 503: "Try later"}
    if reply.status_code in known:
        return known[reply.status_code]
    if question == "Create the post":
        return "Something unreadable" if "Welcome" in reply.text else "Done"
    return "This post" if "Once" in reply.text else "Nothing"


def post_in(store: Store, name: str) -> Post:
    post = store.add(name, "Once", (), NINE - timedelta(hours=1))
    ready = {"state": "approved", "slot": NINE, "media": ()}
    return store.change(post, NINE - timedelta(hours=1), "Approved.", **ready)


def usual(network: Callable, trouble: Trouble | None, folder: str) -> dict:
    story = Story(network, trouble)
    try:
        says = try_three_times(story.network, post_in(Store(folder, durable=False), story.network.name))
    except Killed:
        says = "nothing"
    for _ in range(12):
        story.clock.forward(seconds=15)
        story.land()
    return story.told(says)


def careful(network: Callable, trouble: Trouble | None, folder: str) -> dict:
    story = Story(network, trouble)
    store = Diary(folder, lambda state, text: story.step("note", state=state, text=text))
    post = post_in(store, story.network.name)
    story.steps.clear()
    done = {"live" if story.network.shows_posts else "accepted", "asking", "failed", "missed"}
    while store.post(post.id).state not in done:
        try:
            Publisher(store, story.network, story.clock).round()
        except Killed:
            story.clock.forward(minutes=1)
            story.step("starts", text="Somebody starts it again")
        story.clock.forward(seconds=15)
        story.land()
    return story.told(store.post(post.id).state)


def everything() -> dict:
    told = {}
    for name, network in NETWORKS.items():
        for trouble in [None, *Trouble]:
            with TemporaryDirectory() as one, TemporaryDirectory() as two:
                pair = {"usual": usual(network, trouble, one), "careful": careful(network, trouble, two)}
            told.setdefault(name, {})[trouble.name if trouble else ""] = pair
    return told
