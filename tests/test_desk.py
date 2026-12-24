"""The page where a person decides, at a real address and in a real browser."""

import socket
import threading
import time
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest
import uvicorn
from playwright.sync_api import Page, expect, sync_playwright

from lab.networks import Trouble
from lab.simulate import linkedin, mastodon
from publish_once.desk import desk
from publish_once.program import Program
from publish_once.settings import Settings
from publish_once.store import File, Post

SOURCE = "In Norland 61.0% of the bakeries deliver. The average is 31.2%."
TEXT = "In Norland 61.0% of the bakeries deliver.\n\nThe average is 31.2%.\n\nSource: Bread, https://example.org/1"
EVIDENCE = {"source": "Bread", "url": "https://example.org/1", "slides": [], "model": "m", "tries": 1}


@pytest.fixture
def office(build, monkeypatch):
    servers = []

    def opened(network=mastodon) -> Program:
        shop = build(network)
        program = Program(Settings.read(), shop.store, shop.network, clock=shop.clock)
        program.shop = shop
        monkeypatch.setattr(program, "pictures", lambda opening, *_: (picture(program, opening),))
        shop.store.add_idea("https://example.org/1", "Bread", SOURCE, "Bread", shop.clock())
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        servers.append(uvicorn.Server(uvicorn.Config(desk(program), port=port, log_level="critical")))
        threading.Thread(target=servers[-1].run, daemon=True).start()
        while not servers[-1].started:
            time.sleep(0.01)
        program.web = httpx.Client(base_url=f"http://127.0.0.1:{port}")
        return program

    yield opened
    for server in servers:
        server.should_exit = True


def picture(program: Program, alt: str) -> File:
    return File(program.store.keep(alt.encode(), "png"), alt)


def draft(program: Program, text: str = TEXT) -> Post:
    files = (picture(program, text[:20]),)
    return program.store.add(program.network.name, text, files, program.clock(), idea=1, evidence=EVIDENCE)


def decide(program: Program, post: Post, what: str, **more) -> httpx.Response:
    return program.web.post(f"/posts/{post.id}/{what}", json={"seen": post.hash, **more})


def test_from_the_draft_to_the_slot_and_back(office):
    program = office()
    post = draft(program)
    [shown] = program.web.get("/posts").json()["drafts"]
    assert shown["proofs"] == [
        {"sentence": "In Norland 61.0% of the bakeries deliver.", "marks": [[11, 16]]},
        {"sentence": "The average is 31.2%.", "marks": [[15, 20]]},
    ]
    assert decide(program, post, "approve").json()["state"] == "approved"
    plan = program.web.get("/posts").json()["plan"]
    assert len(plan) == 6 and plan[0]["post"]["id"] == post.id and plan[1]["post"] is None
    assert decide(program, post, "back").json()["state"] == "draft"
    assert decide(program, post, "reject").json()["state"] == "rejected"


def test_nobody_approves_what_they_have_not_seen(office):
    program = office()
    post = draft(program)
    program.rewrite(post, "Another text.")
    reply = decide(program, post, "approve")
    assert reply.status_code == 409 and "has changed" in reply.json()["detail"]
    assert program.store.post(post.id).state == "draft"


@pytest.mark.parametrize(
    ("text", "status", "why"),
    [
        ("In Norland it is 62.0%.", 200, None),
        ("a" * 501, 422, "only 500 are allowed"),
        (" \n ", 422, "at least 1 character"),
        ("Taken.", 409, "exists already"),
    ],
)
def test_editing(office, text, status, why):
    program = office()
    post = draft(program)
    program.rewrite(draft(program, "Another."), "Taken.")
    reply = program.web.put(f"/posts/{post.id}", json={"seen": post.hash, "text": text})
    assert reply.status_code == status
    if why:
        assert why in str(reply.json()["detail"])
    else:
        assert program.web.get("/posts").json()["drafts"][0]["unknown"] == ["“62.0%” is not in the source"]


@pytest.mark.parametrize("up", [True, False])
def test_linkedin_leaves_the_question_to_a_person(office, up):
    program = office(linkedin)
    post = draft(program)
    slot = program.plan.approve(post, post.hash, program.clock()).slot
    program.shop.pretend.trouble.append(Trouble.ANSWER_LOST if up else Trouble.REQUEST_LOST)
    program.shop.run(until=slot + timedelta(minutes=5))
    assert len(program.web.get("/posts").json()["asking"]) == 1
    if up:
        place = "https://www.linkedin.com/feed/update/urn:li:share:7001/"
        found = decide(program, post, "found", url=place).json()
        assert (found["state"], found["url"]) == ("live", place)
    else:
        assert decide(program, post, "again").json()["state"] == "approved"
    program.shop.run(days=1)
    assert len(program.shop.pretend.posts()) == 1


def test_what_is_published_cannot_be_decided_again(office):
    program = office()
    post = draft(program)
    slot = program.plan.approve(post, post.hash, program.clock()).slot
    program.shop.run(until=slot + timedelta(minutes=5))
    for what in ("approve", "reject", "back", "again", "found"):
        assert decide(program, post, what).status_code == 409
    assert decide(program, replace(post, id=99), "approve").status_code == 404


def test_other_websites_have_no_say(office):
    program = office()
    post = draft(program)
    order = {"json": {"seen": post.hash}, "headers": {"Sec-Fetch-Site": "cross-site"}}
    assert program.web.post(f"/posts/{post.id}/approve", **order).status_code == 403
    assert program.web.get("/posts", headers={"Host": "evil.example"}).status_code == 400
    assert program.store.post(post.id).state == "draft"
    assert "default-src 'self'" in program.web.get("/").headers["Content-Security-Policy"]
    assert program.web.get("/files/..%2Fposts.db").status_code == 404


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def visit(browser):
    """Opens the desk and collects everything the browser complains about."""
    complaints = []

    def opened(program: Program, **options) -> Page:
        page = browser.new_page(**options)
        page.clock.install()
        page.on(
            "console",
            lambda line: line.type == "error" and "resource" in line.text or complaints.append(line.text),
        )
        page.on("pageerror", lambda error: complaints.append(str(error)))
        page.goto(str(program.web.base_url))
        page.locator("#past p, #past details").first.wait_for()
        return page

    yield opened
    assert not complaints


def test_reading_editing_approving(office, visit):
    program = office()
    draft(program)
    page = visit(program)
    expect(page.locator("mark")).to_have_text(["61.0%", "31.2%"])
    page.get_by_role("button", name="Edit").click()
    page.get_by_label("Text of the post").fill("In Norland 99% of the bakeries deliver.")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("“99%” is not in the source.")).to_be_visible()
    page.get_by_role("button", name="Approve for Tue 1 Dec, 09:00").click()
    expect(page.get_by_text("Nothing is waiting for you.")).to_be_visible()
    expect(page.locator("#plan li").first).to_contain_text("In Norland 99%")
    page.get_by_role("button", name="Take back").click()
    expect(page.locator("#drafts article")).to_have_count(1)


def test_the_desk_keeps_up_while_somebody_reads_and_writes(office, visit):
    """What is new appears by itself. It neither closes what is open nor takes away what is being written."""
    program = office()
    first = program.plan.approve(post := draft(program), post.hash, program.clock())
    program.shop.run(until=first.slot + timedelta(minutes=5))
    draft(program, "First draft.")
    page = visit(program)
    page.locator("#past summary").click()
    page.get_by_role("button", name="Edit").click()
    page.get_by_label("Text of the post").fill("Half a senten")
    second = program.plan.approve(post := draft(program, "Second."), post.hash, program.clock())
    program.store.change(second, program.clock(), "HTTP 401: expired", state="failed")
    draft(program, "Third.")
    page.clock.fast_forward(5000)
    expect(page.locator("#alerts")).to_contain_text("was refused. HTTP 401: expired")
    expect(page.locator("#drafts article")).to_have_count(2)
    expect(page.locator("#past details")).to_have_count(2)
    expect(page.locator("#past details[open]")).to_contain_text("Seen from outside.")
    expect(page.get_by_label("Text of the post")).to_be_focused()
    page.keyboard.type("ce")
    expect(page.get_by_label("Text of the post")).to_have_value("Half a sentence")


def test_nobody_approves_the_old_text_while_writing_a_new_one(office, visit):
    program = office()
    post = draft(program)
    page = visit(program)
    page.get_by_role("button", name="Edit").click()
    page.get_by_label("Text of the post").fill("The new text.")
    expect(page.get_by_role("button")).to_have_text(["Save", "Cancel"])
    page.get_by_role("button", name="Save").click()
    page.get_by_role("button", name="Approve").click()
    expect(page.locator("#plan")).to_contain_text("The new text.")
    assert program.store.post(post.id).text == "The new text."


def test_two_windows(office, visit):
    """What somebody writes in one window does not vanish when the draft is approved in the other."""
    program = office()
    post = draft(program)
    page = visit(program)
    page.get_by_role("button", name="Edit").click()
    page.get_by_label("Text of the post").fill("Half a sentence")
    program.plan.approve(post, post.hash, program.clock())
    page.clock.fast_forward(5000)
    expect(page.locator("#plan li").first).to_contain_text("In Norland")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("The post has changed in the meantime.")).to_be_visible()
    expect(page.get_by_label("Text of the post")).to_have_value("Half a sentence")
    page.get_by_role("button", name="Cancel").click()
    expect(page.get_by_text("Nothing is waiting for you.")).to_be_visible()


def test_the_address_that_somebody_has_typed(office, visit):
    """It stays when another question appears. Its card goes when the question is answered elsewhere."""
    program = office(linkedin)
    program.shop.pretend.trouble.extend([Trouble.ANSWER_LOST] * 2)
    drafts = [draft(program, f"Post {number}.") for number in range(2)]
    first, second = [program.plan.approve(post, post.hash, program.clock()) for post in drafts]
    program.shop.run(until=first.slot + timedelta(minutes=5))
    page = visit(program)
    field = page.locator(f"#question-{first.id} input")
    field.fill("https://www.linkedin.com/posts/1")
    field.blur()
    program.shop.run(until=second.slot + timedelta(minutes=5))
    page.clock.fast_forward(5000)
    expect(page.locator("#questions article")).to_have_count(2)
    expect(field).to_have_value("https://www.linkedin.com/posts/1")
    decide(program, first, "found")
    page.clock.fast_forward(5000)
    expect(page.locator("#questions article")).to_have_count(1)
    expect(field).to_have_count(0)


def test_with_the_keyboard(office, visit):
    """The focus stays in its place, but never jumps to the approval of a post that nobody has read."""
    program = office()
    posts = [draft(program, f"Post {number}.") for number in range(3)]
    program.shop.run(until=program.plan.approve(posts[0], posts[0].hash, program.clock()).slot)
    page = visit(program)
    page.locator("#past summary").focus()
    page.keyboard.press("Enter")
    program.shop.run(minutes=5)
    page.clock.fast_forward(5000)
    expect(page.locator("#past .log")).to_contain_text("Seen from outside.")
    expect(page.locator("#past summary")).to_be_focused()
    page.get_by_role("button", name="Approve").first.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#drafts article")).to_have_count(1)
    expect(page.locator("#drafts")).to_be_focused()


def test_the_program_does_not_answer(office, visit):
    program = office()
    draft(program)
    page = visit(program)
    page.route("**/posts**", lambda route: route.abort())
    page.get_by_role("button", name="Reject").click()
    expect(page.get_by_text("The program does not answer. Look again")).to_be_visible()
    page.unroute("**/posts**")
    page.get_by_role("button", name="Reject").click()
    expect(page.get_by_text("Nothing is waiting for you.")).to_be_visible()
    expect(page.locator("#told")).to_be_empty()


def test_a_text_that_is_too_long_is_not_lost(office, visit):
    program = office()
    for number in range(4):
        draft(program, f"Draft {number}.")
    page = visit(program)
    page.get_by_role("button", name="Edit").last.click()
    page.get_by_label("Text of the post").fill("a" * 501)
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("only 500 are allowed")).to_be_in_viewport()
    expect(page.get_by_label("Text of the post")).to_have_value("a" * 501)
    page.get_by_role("button", name="Cancel").click()
    expect(page.locator("#drafts article")).to_have_count(4)
    expect(page.locator("textarea")).to_have_count(0)


def test_the_button_names_the_slot_that_the_post_gets(office, visit):
    program = office()
    for number in range(6):
        program.plan.approve(post := draft(program, f"Post {number}."), post.hash, program.clock())
    draft(program)
    page = visit(program)
    page.get_by_role("button", name="Approve for Fri 4 Dec, 09:00").click()
    expect(page.get_by_text("Nothing is waiting for you.")).to_be_visible()
    assert program.store.posts("approved")[-1].slot.isoformat() == "2026-12-04T08:00:00+00:00"


def test_a_late_post_can_still_be_stopped(office, visit):
    program = office()
    post = program.plan.approve(post := draft(program), post.hash, program.clock())
    program.shop.pretend.trouble.extend([Trouble.NO_CONNECTION] * 99)
    program.shop.run(until=post.slot + timedelta(minutes=20))
    page = visit(program)
    expect(page.locator("#problems")).to_contain_text("has not gone out yet. No connection to the network.")
    expect(page.locator("#plan li").first).to_contain_text("Late. No connection to the network.")
    page.get_by_role("button", name="Take back").click()
    expect(page.locator("#drafts article")).to_have_count(1)
    program.shop.run(hours=1)
    assert not program.shop.pretend.posts()


@pytest.mark.parametrize("width", [320, 1280])
def test_long_words_fit_and_markup_stays_text(office, visit, width):
    program = office(linkedin)
    nasty = "<img src=x onerror=alert(1)>" + "Donaudampfschifffahrtsgesellschaft" * 4
    posts = [draft(program, f"{number} {nasty}") for number in range(4)]
    slots = [program.plan.approve(post, post.hash, program.clock()).slot for post in posts[:3]]
    program.shop.pretend.trouble.append(Trouble.ANSWER_LOST)
    program.shop.run(until=slots[1] + timedelta(minutes=5))
    page = visit(program, viewport={"width": width, "height": 800})
    for part in ("#alerts article", "#drafts article", "#plan li", "#past details"):
        expect(page.locator(part).first).to_contain_text(nasty)
    page.locator("#past summary").first.click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
