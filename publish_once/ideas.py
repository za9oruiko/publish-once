"""Collects ideas from RSS and Atom feeds, and from a list of your own.

No scraping of social networks: their terms forbid it. A feed is there to be read by programs.
"""

import html
import re
import time
from datetime import datetime
from urllib.parse import urlsplit

import feedparser
import httpx

from publish_once.store import Store

ENOUGH = 700  # characters; with less there is nothing to write about
MOST = 6000
PAGES = 5  # new pages in one round, with a pause after each: a source that is asked too often closes the door
PAUSE = 5.0


def reader() -> httpx.Client:
    return httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "feed-reader/1.0"})


def collect(store: Store, feeds: dict[str, str], now: datetime, http: httpx.Client | None = None) -> None:
    """One look at every feed. How it went is written down, because a broken source looks like a quiet one."""
    http = http or reader()
    for source, url in feeds.items():
        new, error = 0, None
        try:
            unknown = [entry for entry in entries(http, url) if not store.has_idea(entry.link)]
            for entry in unknown[:PAGES]:
                summary = entry.get("summary", "")
                text = article(summary) or plain(summary)
                if len(text) < ENOUGH and near(entry.link, url):
                    text = article(http.get(entry.link).raise_for_status().text)
                    time.sleep(PAUSE)
                if len(text) >= ENOUGH:
                    new += store.add_idea(entry.link, plain(entry.title), text[:MOST], source, now)
        except (httpx.HTTPError, ValueError) as problem:
            error = str(problem).splitlines()[0]
        store.feed_answered(url, now, new, error)


def entries(http: httpx.Client, url: str) -> list:
    feed = feedparser.parse(http.get(url).raise_for_status().content)
    if not feed.version:
        raise ValueError("This is not a feed.")
    return [entry for entry in feed.entries if entry.get("link", "").startswith("https://")]


def near(link: str, feed: str) -> bool:
    """Only pages of the feed's own site are opened. A feed must not send the program elsewhere."""
    return urlsplit(link).hostname == urlsplit(feed).hostname


def plain(page: str) -> str:
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", page))).strip()
    return re.sub(r" ([,.;:!?)])", r"\1", text)  # a tag often ends just before a comma


def article(page: str) -> str:
    """The sentences of a page: paragraphs that end like one. Menus and buttons do not."""
    page = re.sub(r"<(script|style|nav|header|footer|aside)\b.*?</\1>", " ", page, flags=re.S | re.I)
    parts = [plain(part) for part in re.findall(r"<p\b[^>]*>(.*?)</p>", page, flags=re.S | re.I)]
    return "\n".join(part for part in parts if len(part) > 60 and part[-1] in '.!?:)”"')
