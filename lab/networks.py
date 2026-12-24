"""Networks that go wrong on purpose.

They answer the way the documentation says, and they fail the way real networks have failed. Everything runs
inside the program: no request leaves the computer.
"""

import json
import re
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email import message_from_bytes
from enum import StrEnum
from urllib.parse import unquote

import httpx


class Trouble(StrEnum):
    """What can happen to the one request that creates a post."""

    ANSWER_LOST = "the post arrives, the answer gets lost"
    REQUEST_LOST = "the request gets lost"
    LANDS_LATE = "the request arrives after the program has stopped waiting"
    ERROR_AFTER = "the network posts and then answers with an error"
    ERROR_BEFORE = "the network answers with an error and posts nothing"
    NONSENSE = "the network posts and answers with something unreadable"
    NO_CONNECTION = "no connection"
    PAUSE = "the network asks for a pause"
    KILLED_BEFORE = "the program dies before the request arrives"
    KILLED_AFTER = "the program dies after the request has arrived"


class Killed(BaseException):
    """The program stops here, without a chance to clean up."""


@dataclass
class Seen:
    """A post as readers see it."""

    id: str
    text: str
    at: datetime
    media: list[str]


@dataclass
class Pretend:
    clock: Callable[[], datetime]
    trouble: deque = field(default_factory=deque)  # for the next requests that create a post, None for luck
    during: Callable[[], None] | None = None  # called while a post is being created
    late_by: timedelta = timedelta(seconds=90)
    works_on_files: timedelta = timedelta(0)
    hides_for: timedelta = timedelta(0)  # how long a new post stays invisible
    wants_login: bool = False  # strangers get a page, but not the post
    bumpy: Callable[[], bool] = lambda: False  # whether the next upload or look fails
    requests: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.up: list[Seen] = []
        self.late: list[tuple[datetime, tuple]] = []
        self.files: dict[str, datetime] = {}
        self.transport = httpx.MockTransport(self._answer)

    def posts(self) -> list[Seen]:
        """Everything a reader can find, the newest first."""
        for landing in [one for one in self.late if one[0] <= self.clock()]:
            self.late.remove(landing)
            with suppress(Answer):
                self._publish(*landing[1])
        return self.up[::-1]

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.posts()
        self.requests.append(f"{request.method} {request.url.path}")
        creates = request.method == "POST" and request.url.path.endswith(("/statuses", "/posts"))
        if not creates and self.bumpy():
            raise httpx.ReadTimeout("no answer")
        return self.answer(request)

    def _publish(self, text: str, media: list[str], key: str | None) -> Seen:
        self.up.append(Seen(self.name_of(len(self.up) + 1), text, self.clock(), media))
        return self.up[-1]

    def _create(self, *order) -> Seen:
        """Creates a post, or whatever the trouble makes of it."""
        if self.during:
            self.during()
        trouble = self.trouble.popleft() if self.trouble else None
        if trouble == Trouble.NO_CONNECTION:
            raise httpx.ConnectError("no connection")
        if trouble == Trouble.PAUSE:
            raise Answer(429, {"message": "Too many requests"}, {"Retry-After": "120"})
        if trouble == Trouble.REQUEST_LOST:
            raise httpx.ReadTimeout("no answer")
        if trouble == Trouble.KILLED_BEFORE:
            raise Killed
        if trouble == Trouble.ERROR_BEFORE:
            raise Answer(503, {"message": "Try again later"})
        if trouble == Trouble.LANDS_LATE:
            self.late.append((self.clock() + self.late_by, order))
            raise httpx.ReadTimeout("no answer")
        post = self._publish(*order)
        if trouble == Trouble.ANSWER_LOST:
            raise httpx.ReadTimeout("no answer")
        if trouble == Trouble.KILLED_AFTER:
            raise Killed
        if trouble == Trouble.ERROR_AFTER:
            raise Answer(502, {"message": "Bad gateway"})
        if trouble == Trouble.NONSENSE:
            raise Answer(200, "<html>Welcome</html>")
        return post


class Answer(Exception):
    """An answer that ends the request early."""

    def __init__(self, status: int, body: object = None, headers: dict | None = None):
        super().__init__(status)
        content = body if isinstance(body, str) else json.dumps(body)
        self.response = httpx.Response(status, text=content, headers=headers)


@dataclass
class PretendMastodon(Pretend):
    knows_keys: bool = True  # GoToSocial does not
    home: str = "https://social.example"

    def __post_init__(self):
        super().__post_init__()
        self.keys: dict[str, tuple[datetime, Seen]] = {}
        self.contents: dict[str, bytes] = {}
        self.alts: dict[str, str] = {}

    def name_of(self, number: int) -> str:
        return str(number)

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/@robin/"):
            return self._page(path.rpartition("/")[2])
        if request.headers.get("Authorization") != "Bearer secret":
            return httpx.Response(401, json={"error": "The access token is invalid"})
        try:
            if request.method == "POST" and path == "/api/v2/media":
                return httpx.Response(200, json={"id": self._add_file(request)})
            if path.startswith("/api/v1/media/"):
                done = self.files[path.rpartition("/")[2]] <= self.clock()
                return httpx.Response(200 if done else 206, json={})
            if request.method == "POST" and path == "/api/v1/statuses":
                order = json.loads(request.content)
                key = request.headers.get("Idempotency-Key")
                post = self._create(order["status"], order["media_ids"], key)
                return httpx.Response(200, json=self._status(post))
        except Answer as early:
            return early.response
        if path == "/api/v1/accounts/verify_credentials":
            return httpx.Response(200, json={"id": "7"})
        if path == "/api/v1/accounts/7/statuses":
            before = int(request.url.params.get("max_id", 10**9))
            older = [post for post in self.posts() if int(post.id) < before]
            return httpx.Response(200, json=[self._status(post) for post in older[:40]])
        return httpx.Response(404, json={"error": "Record not found"})

    def _add_file(self, request: httpx.Request) -> str:
        name = f"file-{len(self.files) + 1}"
        self.files[name] = self.clock() + self.works_on_files
        kind = b"Content-Type: " + request.headers["Content-Type"].encode()
        for part in message_from_bytes(kind + b"\r\n\r\n" + request.content).get_payload():
            if part.get_filename():
                self.contents[name] = part.get_payload(decode=True)
            else:
                self.alts[name] = part.get_payload(decode=True).decode()
        return name

    def _publish(self, text: str, media: list[str], key: str | None) -> Seen:
        if key in self.keys:
            kept_at, first = self.keys[key]
            if self.clock() - kept_at < timedelta(hours=1):
                return first
        post = super()._publish(text, media, key)
        if self.knows_keys and key:
            self.keys[key] = self.clock(), post
        return post

    def _status(self, post: Seen) -> dict:
        words = post.text.replace("&", "&amp;").replace("<", "&lt;").replace("\n\n", "</p><p>")
        words = re.sub(r"#(\w+)", rf'<a href="{self.home}/tags/\1">#<span>\1</span></a>', words)
        return {
            "id": post.id,
            "url": f"{self.home}/@robin/{post.id}",
            "created_at": post.at.isoformat(),
            "content": f"<p>{words}</p>",
        }

    def _page(self, number: str) -> httpx.Response:
        if self.wants_login:
            return httpx.Response(200, html="<h1>Please sign in</h1>")
        for post in self.posts():
            if post.id == number and self.clock() >= post.at + self.hides_for:
                return httpx.Response(200, html=f"<title>Robin</title>{self._status(post)['content']}")
        return httpx.Response(404, html="<h1>Not found</h1>")


@dataclass
class PretendLinkedIn(Pretend):
    refuses_twins: bool = True  # seen in practice, not promised anywhere
    retired: str = "202511"  # this version of the API and older ones are refused

    def name_of(self, number: int) -> str:
        return f"urn:li:share:{7000 + number}"

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        if request.method == "PUT":
            return httpx.Response(201)
        version = request.headers.get("LinkedIn-Version", "")
        if version <= self.retired:
            error = f"Requested version {version}01 is not active"
            return httpx.Response(426, json={"status": 426, "code": "NONEXISTENT_VERSION", "message": error})
        try:
            if upload := re.fullmatch(r"/rest/(document|image)s", path):
                name = f"urn:li:{upload[1]}:D{len(self.files) + 1}"
                self.files[name] = self.clock() + self.works_on_files
                place = {"uploadUrl": "https://www.linkedin.example/upload", upload[1]: name}
                return httpx.Response(200, json={"value": place})
            if file := re.fullmatch(r"/rest/(?:document|image)s/(.+)", path):
                done = self.files[file[1]] <= self.clock()
                return httpx.Response(200, json={"status": "AVAILABLE" if done else "PROCESSING"})
            if request.method == "POST" and path == "/rest/posts":
                return httpx.Response(
                    201, headers={"x-restli-id": self._take(json.loads(request.content)).id}
                )
        except Answer as early:
            return early.response
        return httpx.Response(403, json={"status": 403, "message": "Not enough permissions to access: posts"})

    def _take(self, order: dict) -> Seen:
        media = order.get("content", {}).get("media", {}).get("id")
        return self._create(re.sub(r"\\(.)", r"\1", order["commentary"]), [media] if media else [], None)

    def _publish(self, text: str, media: list[str], key: str | None) -> Seen:
        for post in self.up:
            if self.refuses_twins and post.text == text:
                raise Answer(422, {"status": 422, "message": f"Content is a duplicate of {post.id}"})
        return super()._publish(text, media, key)
