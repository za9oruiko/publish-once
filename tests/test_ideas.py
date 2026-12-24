"""Reading feeds politely, and noticing when one goes silent."""

import httpx
import pytest

from publish_once import ideas
from publish_once.store import Store

HOME = "https://news.example"
LONG = "<p>" + "A sentence that says something about <b>bread</b>, and is long enough. " * 12 + "</p>"


def feed(*entries: tuple[str, str]) -> str:
    items = "".join(
        f"<item><title>News</title><link>{link}</link><description><![CDATA[{text}]]></description></item>"
        for link, text in entries
    )
    return f'<rss version="2.0"><channel><title>News</title>{items}</channel></rss>'


@pytest.fixture
def web(monkeypatch):
    """Pages by address. Everything that is opened gets written down."""
    monkeypatch.setattr(ideas, "PAUSE", 0)
    pages, opened = {}, []

    def answer(request: httpx.Request) -> httpx.Response:
        opened.append(str(request.url))
        page = pages.get(str(request.url), 404)
        return httpx.Response(page) if isinstance(page, int) else httpx.Response(200, text=page)

    http = httpx.Client(transport=httpx.MockTransport(answer))
    return pages, opened, http


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path, durable=False)


def test_a_long_text_in_the_feed_is_enough(web, store, now):
    pages, opened, http = web
    pages[f"{HOME}/feed"] = feed((f"{HOME}/1", f"<nav>Menu</nav><p>Share</p>{LONG}"))
    ideas.collect(store, {"News": f"{HOME}/feed"}, now, http)
    [idea] = store.ideas()
    assert idea.text.startswith("A sentence that says something about bread, and is long enough.")
    assert "Menu" not in idea.text and "Share" not in idea.text
    assert opened == [f"{HOME}/feed"]


def test_for_a_short_one_the_page_is_opened_once(web, store, now):
    pages, opened, http = web
    pages[f"{HOME}/feed"] = feed((f"{HOME}/1", "Short."))
    pages[f"{HOME}/1"] = f"<script>var x</script><footer>{LONG}</footer>{LONG}"
    for _ in range(3):
        ideas.collect(store, {"News": f"{HOME}/feed"}, now, http)
    assert len(store.ideas()) == 1
    assert opened.count(f"{HOME}/1") == 1


def test_a_feed_cannot_send_the_program_elsewhere(web, store, now):
    pages, opened, http = web
    links = ["https://elsewhere.example/1", "http://127.0.0.1:8000/posts", "file:///etc/passwd", "https:///1"]
    pages[f"{HOME}/feed"] = feed(*((link, "Short.") for link in links))
    ideas.collect(store, {"News": f"{HOME}/feed"}, now, http)
    assert opened == [f"{HOME}/feed"] and not store.ideas()


def test_a_few_pages_at_a_time(web, store, now):
    pages, opened, http = web
    pages[f"{HOME}/feed"] = feed(*((f"{HOME}/{n}", "Short.") for n in range(20)))
    pages |= {f"{HOME}/{n}": LONG for n in range(20)}
    ideas.collect(store, {"News": f"{HOME}/feed"}, now, http)
    assert len(opened) == 1 + ideas.PAGES


@pytest.mark.parametrize(
    ("page", "error"), [(401, "401 Unauthorized"), ("<h1>Hello</h1>", "not a feed"), (feed(), None)]
)
def test_a_broken_source_is_written_down_and_does_not_stop_the_others(web, store, now, page, error):
    pages, _, http = web
    pages[f"{HOME}/broken"] = page
    pages[f"{HOME}/feed"] = feed((f"{HOME}/1", LONG))
    ideas.collect(store, {"Broken": f"{HOME}/broken", "News": f"{HOME}/feed"}, now, http)
    broken, fine = store.feeds()
    assert fine["error"] is None and len(store.ideas()) == 1
    assert error in broken["error"] if error else broken["error"] is None
