"""Everything the program knows, in one SQLite file and a folder of pictures."""

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
create table if not exists ideas (
  id integer primary key,
  url text not null unique,
  title text not null,
  text text not null,
  source text not null,
  found_at text not null,
  state text not null default 'new',
  note text not null default ''
);
create table if not exists posts (
  id integer primary key,
  idea integer references ideas,
  network text not null,
  text text not null,
  files text not null,
  evidence text not null,
  hash text not null,
  state text not null,
  note text not null,
  version integer not null default 1,
  slot text,
  media text,
  sent_at text,
  next_at text,
  tries integer not null default 0,
  remote text,
  url text,
  unique (network, hash)
);
create index if not exists posts_by_state on posts (state);
-- A post that will not go out gives its slot back.
create unique index if not exists one_post_in_a_slot on posts (network, slot)
  where state not in ('failed', 'missed', 'rejected');
create table if not exists events (
  id integer primary key,
  post integer not null references posts,
  at text not null,
  state text not null,
  note text not null
);
create trigger if not exists events_are_not_changed before update on events
  begin select raise(abort, 'What happened stays written down.'); end;
create trigger if not exists events_are_not_deleted before delete on events
  begin select raise(abort, 'What happened stays written down.'); end;
create table if not exists feeds (
  url text primary key,
  asked_at text not null,
  new_at text not null,
  error text
);
create table if not exists told (problem text primary key, at text not null);
"""

# Every way a post can go. Anything else is a mistake in the program and is refused.
NEXT = {
    "draft": {"approved", "rejected", "asking"},
    "approved": {"sending", "accepted", "failed", "missed", "draft", "asking"},
    "sending": {"accepted", "approved", "failed", "unsure", "asking"},
    "unsure": {"accepted", "approved", "asking"},
    "asking": {"live", "approved"},
    "accepted": {"live", "asking"},
    "live": {"asking"},
    "failed": {"approved", "rejected", "asking"},
    "missed": {"approved", "rejected", "asking"},
    "rejected": {"asking"},
}


class Twin(Exception):
    """The same post exists already."""


class SlotTaken(Exception):
    """Another post goes out at that time."""


class Changed(Exception):
    """The post is no longer what a person approved."""


@dataclass(frozen=True)
class File:
    name: str  # the hash of the content and the ending, so a file cannot change unnoticed
    alt: str


@dataclass(frozen=True)
class Post:
    id: int
    idea: int | None
    network: str
    text: str
    files: tuple[File, ...]
    evidence: dict
    hash: str
    state: str
    note: str
    version: int
    slot: datetime | None  # when it should go out
    media: tuple[str, ...] | None  # what the network calls the uploaded files
    sent_at: datetime | None  # when the first request went out
    next_at: datetime | None  # not to be touched before
    tries: int
    remote: str | None  # what the network calls the post
    url: str | None


@dataclass(frozen=True)
class Idea:
    id: int
    url: str
    title: str
    text: str
    source: str


def fingerprint(text: str, files: tuple[File, ...]) -> str:
    """Stands for everything a reader will see."""
    parts = [text, *(part for file in files for part in (file.name, file.alt))]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def plain(value: object) -> object:
    """The form in which SQLite keeps a value. Times are in UTC, so that they sort as text."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="seconds")
    return json.dumps(value) if isinstance(value, tuple | list | dict) else value


def when(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


class Store:
    def __init__(self, folder: Path | str, durable: bool = True):
        self.folder = Path(folder)
        self.durable = durable
        self.threads = threading.local()
        (self.folder / "files").mkdir(parents=True, exist_ok=True)
        self.db.executescript(SCHEMA)

    @property
    def db(self) -> sqlite3.Connection:
        """One connection for each thread, so that threads are kept apart in the same way as processes."""
        if not hasattr(self.threads, "db"):
            db = sqlite3.connect(self.folder / "posts.db", timeout=30, isolation_level=None)
            db.row_factory = sqlite3.Row
            db.execute("pragma journal_mode = wal")
            db.execute("pragma foreign_keys = on")
            # What is written before a request goes out has to survive a power cut.
            db.execute(f"pragma synchronous = {'full' if self.durable else 'off'}")
            db.execute(f"pragma fullfsync = {'on' if self.durable else 'off'}")
            self.threads.db = db
        return self.threads.db

    @contextmanager
    def writing(self):
        self.db.execute("begin immediate")
        try:
            yield self.db
        except BaseException:
            self.db.execute("rollback")
            raise
        self.db.execute("commit")

    # Posts

    def add(
        self, network: str, text: str, files: tuple[File, ...], at: datetime, note: str = "Written.",
        idea: int | None = None, evidence: dict | None = None,
    ) -> Post:  # fmt: skip
        with self.writing() as db:
            try:
                row = db.execute(
                    "insert into posts (idea, network, text, files, evidence, hash, state, note)"
                    " values (?, ?, ?, ?, ?, ?, 'draft', ?)",
                    [idea, network, text, plain([[file.name, file.alt] for file in files]),
                     plain(evidence or {}), fingerprint(text, files), note],
                )  # fmt: skip
            except sqlite3.IntegrityError as error:
                raise Twin("This post exists already.") from error
            self._log(db, row.lastrowid, at, "draft", note)
        return self.post(row.lastrowid)

    def post(self, number: int) -> Post | None:
        return next(self._posts("id = ?", number), None)

    def posts(self, *states: str, network: str | None = None) -> list[Post]:
        """In the order of their slots."""
        marks = ", ".join("?" * len(states))
        found = self._posts(f"state in ({marks}) order by slot, id", *states)
        return [post for post in found if network in (None, post.network)]

    def change(self, post: Post, at: datetime, note: str, **columns) -> Post | None:
        """Writes down what happened to a post. Nothing comes back if somebody else was faster.

        The version makes sure of that: of two workers that hold the same post, only one can move it on.
        """
        state = columns.get("state", post.state)
        if state != post.state:
            if state not in NEXT[post.state]:
                raise ValueError(f"A post cannot go from {post.state} to {state}.")
            columns = {"next_at": None, "tries": 0} | columns
        columns = {name: plain(value) for name, value in columns.items()}
        columns |= {"note": note, "version": post.version + 1}
        with self.writing() as db:
            try:
                done = db.execute(
                    f"update posts set {', '.join(f'{name} = ?' for name in columns)}"
                    " where id = ? and version = ?",
                    [*columns.values(), post.id, post.version],
                )
            except sqlite3.IntegrityError as error:
                raise (SlotTaken if "slot" in str(error) else Twin)(str(error)) from error
            if not done.rowcount:
                return None
            if state != post.state or note != post.note:
                self._log(db, post.id, at, state, note)
        return self.post(post.id)

    def edit(self, post: Post, text: str, files: tuple[File, ...], at: datetime) -> Post | None:
        """A new text gets a new fingerprint, so an approval of the old one does not hold for it."""
        if post.state != "draft":
            raise ValueError("Only a draft can be edited.")
        names = [[file.name, file.alt] for file in files]
        return self.change(post, at, "Edited.", text=text, files=names, hash=fingerprint(text, files))

    def events(self, post: int) -> list[dict]:
        rows = self.db.execute("select at, state, note from events where post = ? order by id", [post])
        return [dict(row) for row in rows]

    def asked(self, post: Post) -> bool:
        """Whether a person has looked for the post since it was last sent."""
        last = "select state from events where post = ? and state in ('sending', 'asking') order by id desc"
        return "asking" in (self.db.execute(last, [post.id]).fetchone() or ())

    def _log(self, db: sqlite3.Connection, *event: object) -> None:
        db.execute("insert into events (post, at, state, note) values (?, ?, ?, ?)", list(map(plain, event)))

    def _posts(self, where: str, *values):
        for row in self.db.execute(f"select * from posts where {where}", values):
            fields = dict(row)
            fields["files"] = tuple(File(*file) for file in json.loads(row["files"]))
            fields["evidence"] = json.loads(row["evidence"])
            fields["media"] = None if row["media"] is None else tuple(json.loads(row["media"]))
            for name in ("slot", "sent_at", "next_at"):
                fields[name] = when(row[name])
            yield Post(**fields)

    # Ideas

    def add_idea(self, url: str, title: str, text: str, source: str, at: datetime) -> bool:
        """Whether the idea is new."""
        return bool(
            self.db.execute(
                "insert or ignore into ideas (url, title, text, source, found_at) values (?, ?, ?, ?, ?)",
                [url, title, text, source, plain(at)],
            ).rowcount
        )

    def has_idea(self, url: str) -> bool:
        return bool(self.db.execute("select 1 from ideas where url = ?", [url]).fetchone())

    def ideas(self, state: str = "new") -> list[Idea]:
        """The newest first."""
        rows = self.db.execute(
            "select id, url, title, text, source from ideas where state = ? order by found_at desc, id",
            [state],
        )
        return [Idea(**row) for row in rows]

    def take_idea(self) -> Idea | None:
        """The newest idea. Nobody else gets it, because looking and taking are one step."""
        row = self.db.execute(
            "update ideas set state = 'taken' where id ="
            " (select id from ideas where state = 'new' order by found_at desc, id limit 1)"
            " returning id, url, title, text, source"
        ).fetchone()
        return Idea(**row) if row else None

    def idea(self, number: int | None) -> Idea | None:
        row = self.db.execute(
            "select id, url, title, text, source from ideas where id = ?", [number]
        ).fetchone()
        return Idea(**row) if row else None

    def close(self, idea: Idea, state: str, note: str) -> None:
        self.db.execute("update ideas set state = ?, note = ? where id = ?", [state, note, idea.id])

    def feed_answered(self, url: str, at: datetime, new: int, error: str | None) -> None:
        self.db.execute(
            "insert into feeds values (:url, :at, :at, :error) on conflict do update"
            " set asked_at = :at, new_at = iif(:new, :at, new_at), error = :error",
            {"url": url, "at": plain(at), "new": new, "error": error},
        )

    def feeds(self) -> list[dict]:
        return [
            dict(row) | {"asked_at": when(row["asked_at"]), "new_at": when(row["new_at"])}
            for row in self.db.execute("select * from feeds")
        ]

    # Alarms

    def is_told(self, problem: str) -> bool:
        return bool(self.db.execute("select 1 from told where problem = ?", [problem]).fetchone())

    def told(self, problem: str, at: datetime) -> None:
        self.db.execute("insert or ignore into told values (?, ?)", [problem, plain(at)])

    # Files

    def keep(self, content: bytes, ending: str) -> str:
        """Stores a file under the hash of its content and returns that name."""
        name = f"{hashlib.sha256(content).hexdigest()}.{ending}"
        path = self.folder / "files" / name
        if not path.exists():
            unfinished = path.with_suffix(f".{threading.get_ident()}")
            unfinished.write_bytes(content)
            unfinished.replace(path)
        return name

    def load(self, post: Post) -> list[tuple[File, bytes]]:
        """The files of a post, but only if the whole post is still the one that was approved."""
        try:
            files = [(file, (self.folder / "files" / file.name).read_bytes()) for file in post.files]
        except FileNotFoundError:
            raise Changed("A picture is missing.") from None
        for file, content in files:
            if hashlib.sha256(content).hexdigest() != file.name.partition(".")[0]:
                raise Changed("A picture was changed after the approval.")
        if fingerprint(post.text, post.files) != post.hash:
            raise Changed("The text was changed after the approval.")
        return files
