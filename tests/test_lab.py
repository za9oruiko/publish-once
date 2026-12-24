"""The simulation, the recorded stories, and the page that shows both."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.sync_api import sync_playwright

from lab import simulate, stories
from lab.networks import Trouble
from lab.site import build


def test_only_publish_once_never_posts_twice_and_never_reports_nonsense():
    counts = simulate.everything(posts=300)
    for (network, way), counted in counts.items():
        if way == "publish-once":
            assert counted["twice"] == counted["wrong"] == 0, network
        else:
            assert counted["wrong"], network
    assert counts["GoToSocial", "Try three times"]["twice"] > 30
    assert counts["Mastodon", "Try three times"]["twice"] == 0


def test_every_story_ends_well_or_with_a_question():
    for network, told in stories.everything().items():
        for trouble, pair in told.items():
            careful, last = pair["careful"], pair["careful"]["steps"][-1]
            assert careful["copies"] == 1 or careful["says"] == "asking", (network, trouble)
            assert careful["says"] == last["state"]


def test_a_story_tells_things_in_the_order_in_which_they_happened():
    lost = stories.everything()["GoToSocial"]["ANSWER_LOST"]
    assert [(step["kind"], step.get("state", step["text"])) for step in lost["careful"]["steps"]] == [
        ("note", "sending"),
        ("request", "Create the post"),
        ("note", "unsure"),
        ("request", "What have I posted?"),
        ("note", "accepted"),
        ("request", "What does a stranger see?"),
        ("note", "live"),
    ]
    assert [step["posts"] for step in lost["usual"]["steps"]] == [1, 2]


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    folder = tmp_path_factory.mktemp("site") / "site"
    build(folder, simulated=20)

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(folder)))
    server.socket.listen(64)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 800}, reduced_motion="reduce")
        page.errors = []
        page.on("pageerror", lambda error: page.errors.append(str(error)))
        page.on("console", lambda line: page.errors.append(line.text) if line.type == "error" else None)
        page.goto(f"http://127.0.0.1:{server.server_port}")
        page.wait_for_selector(".proof")
        yield page
        browser.close()
    server.shutdown()


def test_a_reader_can_choose_every_trouble_on_every_network(page):
    assert {box.get_attribute("value") for box in page.locator("#troubles input").all()} == {
        "", *(trouble.name for trouble in Trouble)
    }  # fmt: skip
    for network in stories.NETWORKS:
        page.check(f"#networks input[value={network}]", force=True)
        for trouble in ["", *Trouble.__members__]:
            page.check(f"#troubles input[value='{trouble}']", force=True)
            assert page.locator("#careful .line li").count() > 1
            assert "twice" not in page.inner_text("#careful .verdict")
    page.check("#networks input[value=GoToSocial]", force=True)
    page.check("#troubles input[value=ANSWER_LOST]", force=True)
    assert "Followers see it twice" in page.inner_text("#usual .verdict")
    assert "Followers see it once" in page.inner_text("#careful .verdict")


def test_the_page_shows_the_posts_with_their_proof(page):
    covers = page.locator(".album button")
    assert covers.count() == 6
    covers.nth(2).click()
    assert "79%" in page.inner_text(".post") and "79%" in page.inner_text(".proof")


def test_the_page_is_complete_and_fits_a_small_phone(page):
    assert page.evaluate("document.documentElement.scrollWidth") == 320
    page.wait_for_function("[...document.images].every(image => image.complete && image.naturalWidth)")
    assert not page.errors
