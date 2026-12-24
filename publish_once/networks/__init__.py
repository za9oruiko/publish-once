"""What the program needs from a network, and the ways in which a request can go wrong."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

import httpx

from publish_once.store import File, Post


class NotSent(Exception):
    """Nothing was posted, and another try does no harm: no connection, or the network asked for a pause."""

    def __init__(self, why: str, wait: timedelta | None = None):
        super().__init__(why)
        self.wait = wait


class Refused(Exception):
    """The network said no. Nothing was posted, and the same request would be refused again."""


class Lost(Exception):
    """The request went out and no clear answer came back. The post may be up."""


class CannotLook(Exception):
    """The network does not let the program see its own posts."""


@dataclass(frozen=True)
class Sent:
    id: str
    url: str


class Network(Protocol):
    name: str
    limit: int  # characters in one post
    shows_posts: bool  # whether the program can check what a stranger sees

    def length(self, text: str) -> int:
        """How long a text is by the rules of the network."""

    def upload(self, files: Sequence[tuple[File, bytes]]) -> list[str]:
        """Uploads the files. This can be repeated: a file without a post is seen by nobody."""

    def ready(self, media: Sequence[str]) -> bool:
        """Whether the network has finished processing the files."""

    def create(self, post: Post) -> Sent:
        """Creates the post. This is the only request that readers would see twice."""

    def find(self, post: Post) -> Sent | None:
        """Looks for the post among those that are up. `None` means that it is not there."""

    def is_public(self, post: Post) -> bool:
        """Whether somebody without an account sees the post."""

    def warnings(self, now: datetime) -> list[str]:
        """What will stop working soon."""


def client(transport: httpx.BaseTransport | None = None, **options) -> httpx.Client:
    """Every request gets a fresh connection: on a kept one, a request can get lost before it arrives."""
    limits = httpx.Limits(max_keepalive_connections=0)
    return httpx.Client(transport=transport or httpx.HTTPTransport(limits=limits), timeout=30, **options)


def call(http: httpx.Client, method: str, url: str, **options) -> httpx.Response:
    """Sends one request once and sorts what went wrong into the errors above."""
    try:
        reply = http.request(method, url, **options)
    except (httpx.ConnectError, httpx.ConnectTimeout) as error:
        raise NotSent("No connection to the network.") from error
    except httpx.HTTPError as error:
        raise Lost(f"The answer got lost ({type(error).__name__}).") from error
    status = reply.status_code
    if status == 429:
        wait = reply.headers.get("Retry-After", "")
        wait = timedelta(seconds=min(int(wait), 3600)) if wait.isdecimal() else None
        raise NotSent("The network asks for a pause.", wait)
    if status >= 500 or status == 408:
        raise Lost(f"The network answered with an error (HTTP {status}).")
    if status >= 300:
        raise Refused(f"HTTP {status}: {reason(reply)}")
    return reply


def reason(reply: httpx.Response) -> str:
    """The sentence in which a network says what it does not like."""
    try:
        body = reply.json()
        return str(body.get("message") or body.get("error_description") or body.get("error") or body)[:300]
    except (ValueError, AttributeError):
        return reply.text[:300] or "no reason given"
