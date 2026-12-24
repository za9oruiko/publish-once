"""When posts go out, and what a person decides about them."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from publish_once.store import NEXT, Changed, Post, SlotTaken, Store


@dataclass(frozen=True)
class Plan:
    store: Store
    network: str
    zone: ZoneInfo
    times: Sequence[time]

    def slots(self, start: datetime, days: int) -> Iterator[datetime]:
        """The same local times every day, also when the clocks change."""
        today = start.astimezone(self.zone).date()
        for day in range(days + 1):
            for at in sorted(self.times):
                slot = datetime.combine(today + timedelta(days=day), at, self.zone).astimezone(UTC)
                if start < slot <= start + timedelta(days=days):
                    yield slot

    def approve(self, post: Post, seen: str, now: datetime) -> Post | None:
        """An approval holds for exactly the text and the pictures the person has seen."""
        if seen != post.hash:
            raise Changed("The post was changed after you opened it.")
        return self._next_free(post, now, "Approved")

    def again(self, post: Post, now: datetime) -> Post | None:
        """For a post that did not go out, once a person has decided that it should."""
        return self._next_free(post, now, "Planned again", media=None, remote=None, url=None)

    def taken(self) -> set[datetime]:
        """The slots that have a post. One that was planned again can be up before its slot."""
        states = set(NEXT) - {"failed", "missed", "rejected"}
        return {post.slot for post in self.store.posts(*states, network=self.network)}

    def free(self, now: datetime) -> datetime:
        """The slot that the next approval gets."""
        taken = self.taken()
        return next(slot for slot in self.slots(now, days=366) if slot not in taken)

    def _next_free(self, post: Post, now: datetime, what: str, **columns) -> Post | None:
        for slot in self.slots(now, days=366):
            note = f"{what} for {slot.astimezone(self.zone):%d %b, %H:%M}."
            try:
                return self.store.change(post, now, note, state="approved", slot=slot, **columns)
            except SlotTaken:
                continue
        raise SlotTaken("Every slot of the next year is taken.")
