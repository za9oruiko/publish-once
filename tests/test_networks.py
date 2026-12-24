"""What each network is told, and how its answers are read."""

import json
from datetime import timedelta

import httpx
import pytest

from lab.networks import Trouble
from lab.simulate import gotosocial, linkedin, mastodon
from publish_once.networks import Lost, NotSent, Refused, call
from publish_once.networks.linkedin import LinkedIn, escaped
from publish_once.networks.mastodon import without_spaces, without_tags


@pytest.mark.parametrize("network, copies", [(mastodon, 1), (gotosocial, 2)])
def test_a_request_that_arrives_very_late(build, network, copies):
    """Mastodon recognises the key. A server without keys gets a twin here, as docs/how-it-works.md says."""
    shop = build(network)
    shop.pretend.late_by = timedelta(minutes=10)
    post = shop.approved()
    shop.pretend.trouble.append(Trouble.LANDS_LATE)
    shop.run(until=post.slot + timedelta(minutes=30))
    assert len(shop.pretend.posts()) == copies


def test_the_post_is_found_although_the_clocks_differ_and_others_were_faster(build):
    shop = build(gotosocial)
    shop.pretend.clock = lambda: shop.clock() - timedelta(hours=5)
    post = shop.approved("Ours & only <ours> #here")
    shop.pretend.trouble.append(Trouble.ANSWER_LOST)
    shop.run(until=post.slot + timedelta(minutes=1))
    for number in range(90):
        shop.pretend._publish(f"Somebody else's post {number}", [], None)
    shop.run(minutes=10)
    assert shop.state(post) == "live"
    assert len(shop.pretend.posts()) == 91


@pytest.mark.parametrize("ours_is_up", [True, False])
def test_another_post_says_almost_the_same(build, ours_is_up):
    """15% is not 1.5%. If only the other one is there, the program does not guess, it asks."""
    shop = build(gotosocial)
    post = shop.approved("Prices rose 1.5% in 2026.")
    shop.run(until=post.slot - timedelta(minutes=1))
    shop.pretend.trouble.append(Trouble.ANSWER_LOST if ours_is_up else Trouble.REQUEST_LOST)
    shop.run(minutes=2)
    shop.pretend._publish("Prices rose 15% in 2026.", [], None)
    shop.run(minutes=20)
    assert shop.state(post) == ("live" if ours_is_up else "asking")
    assert len(shop.pretend.posts()) == 1 + ours_is_up


def test_text_is_recognised_however_a_server_dresses_it():
    ours = "Zahlen & Fakten: 20 % <mehr> für @robin@social.example #Büro https://example.org/a?b=1&c=2"
    theirs = (
        '<p>Zahlen &amp; Fakten: 20&nbsp;% &lt;mehr&gt; für <a href="https://social.example/@robin">@<span>robin'
        '</span></a> <a class="hashtag" href="/tags/x">#<span>Büro</span></a><br>'
        '<a href="https://example.org/a?b=1&amp;c=2"><span class="invisible">https://</span>'
        "<span>example.org/a?b=1&amp;c=2</span></a></p>"
    )
    assert without_spaces(without_tags(theirs)) == without_spaces(ours)
    assert without_spaces("20 % more") != without_spaces("2.0 % more")


@pytest.mark.parametrize(
    "answer, error",
    [
        (httpx.ConnectError("refused"), NotSent),
        (httpx.ConnectTimeout("nobody there"), NotSent),
        (httpx.Response(429, headers={"Retry-After": "90"}), NotSent),
        (httpx.ReadTimeout("silence"), Lost),
        (httpx.RemoteProtocolError("cut off"), Lost),
        (httpx.WriteError("cut off"), Lost),
        (httpx.Response(500), Lost),
        (httpx.Response(504), Lost),
        (httpx.Response(408), Lost),
        (httpx.Response(301, headers={"Location": "/elsewhere"}), Refused),
        (httpx.Response(401, json={"error": "expired"}), Refused),
        (httpx.Response(422, text="no JSON"), Refused),
    ],
)
def test_what_a_failure_means(answer, error):
    def respond(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    with pytest.raises(error) as caught:
        call(httpx.Client(transport=httpx.MockTransport(respond)), "POST", "https://social.example/posts")
    assert getattr(caught.value, "wait", None) in (None, timedelta(seconds=90))


def test_linkedin_gets_a_carousel_as_a_document(build):
    shop = build(linkedin)
    orders = []
    answer = shop.pretend.answer
    shop.pretend.answer = lambda request: orders.append(request) or answer(request)
    post = shop.store.add("linkedin", "A (small) test", (_pdf(shop),), shop.clock())
    post = shop.plan.approve(post, post.hash, shop.clock())
    shop.run(until=post.slot + timedelta(minutes=2))
    start, upload, *_, create = orders
    assert start.url.path == "/rest/documents" and start.url.params["action"] == "initializeUpload"
    assert upload.method == "PUT" and upload.content == b"%PDF"
    order = json.loads(create.content)
    assert order["commentary"] == r"A \(small\) test"
    assert order["content"] == {"media": {"id": "urn:li:document:D1", "title": "What the PDF is about"}}
    assert shop.store.post(post.id).url == "https://www.linkedin.com/feed/update/urn:li:share:7001/"


def _pdf(shop):
    from publish_once.store import File

    return File(shop.store.keep(b"%PDF", "pdf"), "What the PDF is about")


def test_linkedin_could_not_read_the_file(build):
    def failed(request):
        return httpx.Response(200, json={"status": "PROCESSING_FAILED"})

    with pytest.raises(Refused, match="could not process"):
        LinkedIn("secret", "urn:li:person:1", httpx.MockTransport(failed)).ready(["urn:li:document:D1"])


def test_signs_with_a_meaning_get_a_backslash():
    assert escaped("a_b (c) #d") == r"a\_b \(c\) \#d"
    assert escaped("100 % sure, isn't it?") == "100 % sure, isn't it?"


def test_the_age_of_the_linkedin_version_is_watched(build):
    shop = build(linkedin)
    assert shop.network.warnings(shop.clock()) == []
    shop.clock.forward(days=285)  # September 2027
    assert "in 2 months" in shop.network.warnings(shop.clock())[0]
