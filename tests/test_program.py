"""From a feed to a post that strangers see, and what happens when one of the parts is broken."""

import json
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest

from lab.samples import FILE, Recorded
from publish_once import __main__ as command
from publish_once import ideas
from publish_once.model import Model, ModelError
from publish_once.program import Program
from publish_once.settings import Settings
from publish_once.store import File

SAMPLES = json.loads(FILE.read_text())["samples"][: ideas.PAGES]


def feed() -> str:
    items = ""
    for sample in SAMPLES:
        text = "".join(f"<p>{part}</p>" for part in sample["text"].splitlines())
        items += f"<item><title>{sample['title']}</title><link>{sample['url']}</link>"
        items += f"<description><![CDATA[{text}]]></description></item>"
    return f'<rss version="2.0"><channel>{items}</channel></rss>'


@pytest.fixture
def program(build, monkeypatch) -> Program:
    """Everything is real except the network, the model and the clock. Drawing has tests of its own."""
    shop = build()
    settings = replace(Settings.read(), feeds={"Eurostat": "https://news.example/feed"})
    program = Program(settings, shop.store, shop.network, Recorded(), clock=shop.clock)
    program.shop, program.told = shop, []
    program.send = program.told.append

    def pictures(opening: str, *_) -> tuple[File, ...]:
        return (File(shop.store.keep(opening.encode(), "png"), opening),)

    web = httpx.MockTransport(lambda request: httpx.Response(200, text=feed()))
    monkeypatch.setattr(program, "pictures", pictures)
    monkeypatch.setattr(ideas, "reader", lambda: httpx.Client(transport=web))
    return program


def test_from_the_feed_to_the_followers(program):
    program.prepare()
    drafts = program.store.posts("draft")
    assert len(drafts) == 4 and len(program.store.ideas()) == 1
    post = program.plan.approve(drafts[0], drafts[0].hash, program.clock())
    program.shop.run(until=post.slot + timedelta(minutes=5))
    assert program.store.post(post.id).state == "live"
    assert [seen.text for seen in program.shop.pretend.posts()] == [post.text]
    program.prepare()
    assert len(program.store.posts("draft")) == 4  # a new one for the one that is gone


def test_without_a_model_the_rest_goes_on(program):
    program.model = None
    program.prepare()
    program.publish()
    assert not program.store.posts("draft") and len(program.store.ideas()) == len(SAMPLES)


def test_the_model_is_out_of_reach(program):
    """The key has no money left: no idea is lost, one alarm goes out, and it ends when the model is back."""

    class Broke:
        name = "broke"

        def ask(self, *_) -> dict:
            raise ModelError("HTTP 402")

    model, program.model = program.model, Broke()
    for _ in range(3):
        program.prepare()
        program.publish()
    assert len(program.store.ideas()) == len(SAMPLES)
    assert [text for text in program.told if "Writing" in text] == ["Writing does not work: HTTP 402"]
    program.model = model
    program.prepare()
    assert not [problem for problem in program.problems() if "Writing" in problem.text]


def test_a_slow_model_does_not_hold_the_post_back(program, monkeypatch):
    """Under cron everything happens in one round. What has to be on time comes first."""

    class Slow:
        name = "slow"

        def ask(self, *_) -> dict:
            program.shop.clock.forward(hours=4)
            raise ModelError("no answer")

    post = program.shop.approved()
    program.shop.clock.now = post.slot
    program.model = Slow()
    monkeypatch.setattr(command, "start", lambda: program)
    command.tick()
    assert [seen.at for seen in program.shop.pretend.posts()] == [post.slot]
    assert "Writing does not work: no answer" in program.told


def test_the_work_goes_on_without_the_sign_of_life(program, monkeypatch):
    def dead(*_, **__):
        raise httpx.ConnectError("no line")

    program.heartbeat = "https://alive.example"
    monkeypatch.setattr(httpx, "get", dead)
    monkeypatch.setattr(command, "start", lambda: program)
    command.tick()
    assert len(program.store.posts("draft")) == 4


def test_a_bad_idea_gets_one_chance(program):
    class Liar(Recorded):
        def ask(self, messages, schema, usage) -> dict:
            return super().ask(messages[:2], schema, usage) | {"body": "Everything grew by 77%."}

    program.model = Liar()
    program.prepare()
    assert not program.store.posts("draft") and not program.store.ideas()
    dropped = program.store.db.execute("select note from ideas where state = 'dropped'").fetchall()
    assert len(dropped) == len(SAMPLES) and all(
        "“77%” is not in the source" in row["note"] for row in dropped
    )


def test_a_feed_is_asked_every_six_hours(program, monkeypatch):
    asked = []
    monkeypatch.setattr(ideas, "collect", lambda store, feeds, now: asked.append(list(feeds)))
    program.store.feed_answered("https://news.example/feed", program.clock(), 1, None)
    program.read()
    program.shop.clock.forward(hours=6)
    program.read()
    assert asked == [[], ["Eurostat"]]


def test_the_sign_of_life_stops_with_the_alarms(program, monkeypatch):
    """Somebody outside waits for this call. If the alarms cannot get out, its absence is all that shows."""
    program.heartbeat, calls = "https://alive.example", []

    def get(url: str, **_) -> httpx.Response:
        calls.append(url)
        return httpx.Response(200, request=httpx.Request("GET", url))

    def dead(text: str) -> None:
        raise httpx.ConnectError("no line")

    monkeypatch.setattr(httpx, "get", get)
    program.publish()
    assert calls == ["https://alive.example"]
    program.send = dead
    program.shop.clock.forward(days=1)
    with pytest.raises(httpx.ConnectError):
        program.publish()
    assert len(calls) == 1


def test_an_edited_text_is_a_new_post(program):
    program.prepare()
    draft = program.store.posts("draft")[0]
    edited = program.rewrite(draft, "A better first line.\n\nAnd the rest.")
    assert edited.files[0].alt == "A better first line."  # it stands on the first slide too
    assert edited.hash != draft.hash and program.store.events(draft.id)[-1]["note"] == "Edited."


@pytest.mark.parametrize(
    ("env", "name"),
    [
        ({}, None),
        ({"MODEL": "some/model"}, None),
        ({"MODEL": "some/model", "OPENROUTER_API_KEY": "key"}, "some/model"),
        ({"MODEL": "local", "MODEL_URL": "http://127.0.0.1:8080/v1"}, "local"),
    ],
)
def test_a_model_needs_a_name_and_a_key(monkeypatch, env, name):
    for variable in ("MODEL", "MODEL_URL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    for variable, value in env.items():
        monkeypatch.setenv(variable, value)
    model = Model.from_env()
    assert (model and model.name) == name
