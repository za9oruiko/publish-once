"""Mastodon, and servers that speak its language."""

import html
import re
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta

import httpx

from publish_once.networks import CannotLook, Refused, Sent, call, client
from publish_once.store import File, Post

CLOCKS_DIFFER = timedelta(days=1)  # far more than usual, because a post that is overlooked goes out twice


class Mastodon:
    name = "mastodon"
    limit = 500
    shows_posts = True

    def __init__(self, url: str, token: str, transport: httpx.BaseTransport | None = None):
        self.api = client(transport, base_url=url, headers={"Authorization": f"Bearer {token}"})
        self.stranger = client(transport, follow_redirects=True)

    def length(self, text: str) -> int:
        """Every link counts as 23 characters, however long it is."""
        return len(re.sub(r"https?://\S+", "x" * 23, text))

    def upload(self, files: Sequence[tuple[File, bytes]]) -> list[str]:
        return [
            call(self.api, "POST", "/api/v2/media", files={"file": (file.name, content)},
                 data={"description": file.alt}).json()["id"]
            for file, content in files
        ]  # fmt: skip

    def ready(self, media: Sequence[str]) -> bool:
        return all(call(self.api, "GET", f"/api/v1/media/{one}").status_code == 200 for one in media)

    def create(self, post: Post) -> Sent:
        # Mastodon recognises a key for one hour. GoToSocial, which speaks the same language, ignores it and
        # posts twice. So the key is only the second line of defence, and `find` comes before any second try.
        status = call(
            self.api, "POST", "/api/v1/statuses", headers={"Idempotency-Key": post.hash},
            json={"status": post.text, "media_ids": list(post.media or ()), "visibility": "public"},
        ).json()  # fmt: skip
        return Sent(status["id"], status["url"])

    def find(self, post: Post) -> Sent | None:
        almost = False
        for status in self._mine(since=post.sent_at - CLOCKS_DIFFER):
            theirs = without_tags(status["content"])
            if without_spaces(theirs) == without_spaces(post.text):
                return Sent(status["id"], status["url"])
            almost |= letters(theirs) == letters(post.text)
        if almost:  # ours with other quotation marks, or another one that says 15 % where ours says 1.5 %
            raise CannotLook("A post that is almost the same is up.")
        return None

    def _mine(self, since: datetime) -> Iterator[dict]:
        """The posts of this account, the newest first."""
        account = call(self.api, "GET", "/api/v1/accounts/verify_credentials").json()["id"]
        page = {"limit": 40, "exclude_reblogs": True}
        while statuses := call(self.api, "GET", f"/api/v1/accounts/{account}/statuses", params=page).json():
            for status in statuses:
                if datetime.fromisoformat(status["created_at"]) < since:
                    return
                yield status
            page["max_id"] = statuses[-1]["id"]

    def is_public(self, post: Post) -> bool:
        try:
            page = call(self.stranger, "GET", post.url).text
        except Refused:
            return False
        # Mastodon puts the text into the head of the page, GoToSocial into the body with tags in between.
        start = without_spaces(post.text)[:60]
        return start in without_spaces(html.unescape(page)) or start in without_spaces(without_tags(page))

    def warnings(self, now: datetime) -> list[str]:
        return []


def without_tags(page: str) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", page))


def without_spaces(text: str) -> str:
    """Every server breaks the lines differently, and leaves out where a mentioned person is at home."""
    return "".join(re.sub(r"(@\w+)@[\w.-]+", r"\1", text).split())


def letters(text: str) -> str:
    return "".join(character for character in without_spaces(text).casefold() if character.isalnum())
