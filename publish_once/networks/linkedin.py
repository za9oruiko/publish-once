"""LinkedIn, through its official Posts API."""

import re
from collections.abc import Sequence
from datetime import datetime
from urllib.parse import quote

import httpx

from publish_once.networks import CannotLook, Lost, Refused, Sent, call, client
from publish_once.store import File, Post

VERSION = "202611"  # LinkedIn keeps a version for at least a year, then every request is refused


class LinkedIn:
    name = "linkedin"
    limit = 3000
    shows_posts = False

    def __init__(self, token: str, author: str, transport: httpx.BaseTransport | None = None):
        self.author = author
        self.api = client(
            transport,
            base_url="https://api.linkedin.com/rest",
            headers={
                "Authorization": f"Bearer {token}",
                "LinkedIn-Version": VERSION,
                "X-Restli-Protocol-Version": "2.0.0",
            },
        )

    def length(self, text: str) -> int:
        return len(text)

    def upload(self, files: Sequence[tuple[File, bytes]]) -> list[str]:
        """A carousel is a PDF, a single picture is an image."""
        uploaded = []
        for file, content in files:
            kind = "document" if file.name.endswith(".pdf") else "image"
            order = {"initializeUploadRequest": {"owner": self.author}}
            place = call(self.api, "POST", f"/{kind}s?action=initializeUpload", json=order).json()["value"]
            call(self.api, "PUT", place["uploadUrl"], content=content)
            uploaded.append(place[kind])
        return uploaded

    def ready(self, media: Sequence[str]) -> bool:
        states = [
            call(self.api, "GET", f"/{kind(urn)}s/{quote(urn, safe='')}").json()["status"] for urn in media
        ]
        if "PROCESSING_FAILED" in states:
            raise Refused("LinkedIn could not process the file.")
        return all(state == "AVAILABLE" for state in states)

    def create(self, post: Post) -> Sent:
        order = {
            "author": self.author,
            "commentary": escaped(post.text),
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if post.media:
            order["content"] = {"media": {"id": post.media[0], "title": post.files[0].alt}}
        try:
            reply = call(self.api, "POST", "/posts", json=order)
        except Refused as no:
            # Not documented, but reported by several tools: LinkedIn refuses a text it already has
            # and names the first post. For this program that is good news.
            if first := re.search(r"duplicate\D*(urn:li:\w+:\d+)", str(no), re.IGNORECASE):
                return self._sent(first[1])
            raise
        if urn := reply.headers.get("x-restli-id"):
            return self._sent(urn)
        raise Lost("LinkedIn said yes but did not name the post.")

    def find(self, post: Post) -> Sent | None:
        raise CannotLook("LinkedIn lets only approved partners read posts.")

    def is_public(self, post: Post) -> bool:
        raise CannotLook("LinkedIn does not want programs to look at its pages.")

    def warnings(self, now: datetime) -> list[str]:
        left = (int(VERSION[:4]) + 1 - now.year) * 12 + int(VERSION[4:]) - now.month
        if left > 2:
            return []
        return [f"LinkedIn may stop accepting version {VERSION} of its API in {max(left, 0)} months."]

    def _sent(self, urn: str) -> Sent:
        return Sent(urn, f"https://www.linkedin.com/feed/update/{urn}/")


def kind(urn: str) -> str:
    return urn.split(":")[2]


def escaped(text: str) -> str:
    """LinkedIn gives these signs a meaning of their own, so each gets a backslash."""
    return re.sub(r"([\\|{}@\[\]()<>#*_~])", r"\\\1", text)
