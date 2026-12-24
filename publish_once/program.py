"""The two halves of the work: one prepares posts, the other publishes them and watches over everything."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx

from publish_once import ideas, watch, writer
from publish_once.drawing import DoesNotFit, draw
from publish_once.model import Model, NoAnswer
from publish_once.networks import Network
from publish_once.plan import Plan
from publish_once.publish import Publisher
from publish_once.settings import Settings
from publish_once.store import File, Post, Store, Twin
from publish_once.watch import Problem

READ_EVERY = timedelta(hours=6)


class Program:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        network: Network,
        model: Model | None = None,
        alarm: str | None = None,
        heartbeat: str | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.settings, self.store, self.network, self.model = settings, store, network, model
        self.plan = Plan(store, network.name, settings.zone, settings.times)
        self.publisher = Publisher(store, network, clock)
        self.send, self.heartbeat, self.clock = watch.messenger(alarm), heartbeat, clock
        self.broken: dict[str, Problem] = {}

    def publish(self) -> None:
        """What has to happen on time. It never waits for a language model."""
        self._try("Publishing", self.publisher.round)
        watch.tell(self.store, self.problems(), self.send, self.clock())
        if self.heartbeat:
            # If the whole program is down, only somebody outside can notice that this call is missing.
            httpx.get(self.heartbeat, timeout=30).raise_for_status()

    def prepare(self) -> None:
        """What may take its time."""
        self._try("Reading feeds", self.read)
        self._try("Writing", self.write)

    def problems(self) -> list[Problem]:
        found = watch.problems(self.store, self.plan, self.network, self.clock())
        return [*self.broken.values(), *found]

    def read(self) -> None:
        now = self.clock()
        asked = {feed["url"]: feed["asked_at"] for feed in self.store.feeds()}
        due = {
            name: url
            for name, url in self.settings.feeds.items()
            if url not in asked or now - asked[url] >= READ_EVERY
        }
        ideas.collect(self.store, due, now)

    def write(self) -> None:
        """Fills the desk with drafts."""
        while self.model and len(self.store.posts("draft")) < self.settings.drafts:
            idea = self.store.take_idea()
            if idea is None:
                return
            try:
                self.keep(writer.write(self.model, idea, self.settings.voice, self.network), idea.id)
            except (writer.NotGoodEnough, NoAnswer, DoesNotFit, Twin) as why:
                # One chance for each idea, so that a bad one does not cost money again and again.
                self.store.close(idea, "dropped", str(why))
            except BaseException:
                self.store.close(idea, "new", "")  # the idea is not to blame
                raise
            else:
                self.store.close(idea, "written", "")

    def keep(self, draft: writer.Draft, idea: int) -> Post:
        """Puts a draft on the desk, together with everything a person needs to judge it."""
        evidence = {
            "source": draft.source,
            "url": draft.url,
            "openings": draft.other_openings,
            "slides": draft.slides,
            "model": draft.model,
            "tries": draft.tries,
            "dollars": draft.usage.dollars,
        }
        files = self.pictures(draft.opening, draft.slides, draft.source, idea)
        return self.store.add(self.network.name, draft.text, files, self.clock(), "Written.", idea, evidence)

    def rewrite(self, post: Post, text: str) -> Post | None:
        """A person has changed the text. Its first line stands on the first slide, so that is drawn again."""
        opening = text.strip().splitlines()[0]
        files = self.pictures(opening, post.evidence["slides"], post.evidence["source"], post.idea)
        return self.store.edit(post, text, files, self.clock())

    def pictures(self, opening: str, slides: list[dict], source: str, idea: int) -> tuple[File, ...]:
        today = self.clock().astimezone(self.settings.zone).date()
        drawing = draw(opening, slides, source, today, ink=idea)
        if self.network.name == "linkedin":  # a carousel is a PDF there
            return (File(self.store.keep(drawing.pdf, "pdf"), opening),)
        alts = [opening, *(" ".join(filter(None, slide.values())) for slide in slides)]
        names = [self.store.keep(picture, "png") for picture in drawing.pictures]
        return tuple(File(name, alt) for name, alt in zip(names, alts, strict=True))

    def _try(self, name: str, part: Callable[[], None]) -> None:
        """One part may fail without taking the others along."""
        try:
            part()
            self.broken.pop(name, None)
        except Exception as problem:
            logging.exception(name)
            key = f"{name} {problem!r} {self.clock():%Y-%m-%d}"
            self.broken[name] = Problem(key, f"{name} does not work: {problem}")
