"""How a draft comes about, with recorded answers in place of a language model."""

import copy

import pytest

from lab.samples import Recorded
from publish_once.networks.linkedin import LinkedIn
from publish_once.networks.mastodon import Mastodon
from publish_once.store import Idea
from publish_once.writer import NotGoodEnough, Voice, write

MASTODON, LINKEDIN = Mastodon("https://social.example", ""), LinkedIn("", "")
IDEA = Idea(
    1, "https://example.org/bread", "Bread", "In Norland 61.0% of the bakeries deliver to the door.\n"
    "In Westmark it is 8.4%. The average is 31.2%, up from 29.9%.", "Office of Bread",
)  # fmt: skip
SLIDE = {"figure": "61.0%", "title": "Norland", "text": "Most bakeries deliver there."}
GOOD = {
    "openings": ["Many bakeries deliver now.", "In Norland 61.0% deliver. In Westmark it is 8.4%.", "61.0%."],
    "body": "The average of all regions is 31.2%. That is more than before.",
    "slides": [SLIDE] * 3,
}


class Scripted:
    """A model that answers what the test tells it to."""

    name = "scripted"

    def __init__(self, *answers: dict):
        self.answers, self.heard = list(answers), []

    def ask(self, messages, schema, usage):
        self.heard.append(messages[-1]["content"])
        return self.answers.pop(0)


def changed(**parts) -> dict:
    return copy.deepcopy(GOOD) | parts


def test_the_opening_with_a_contrast_wins():
    draft = write(Scripted(GOOD), IDEA, Voice(), MASTODON)
    assert draft.opening == "In Norland 61.0% deliver. In Westmark it is 8.4%."
    assert draft.text.endswith(
        "That is more than before.\n\nSource: Office of Bread, https://example.org/bread"
    )


@pytest.mark.parametrize(
    ("bad", "why"),
    [
        (changed(body="Already 62% deliver."), "“62%” is not in the source"),
        (changed(body="The average has doubled."), "“doubled” is not in the source"),
        (changed(body="It was less last year."), "“last year” will be wrong when the post goes out"),
        (changed(body="Unlock the bakery."), "“Unlock” is a worn phrase"),
        (changed(body="What do you think?"), "ends with a question"),
        (changed(body="Bread. " * 80), "only 3"),
        (changed(body=IDEA.text.replace("\n", " ")), "This is copied from the source"),
        (changed(openings=[IDEA.text.splitlines()[0]]), "This is copied from the source"),
        (changed(slides=[SLIDE | {"text": IDEA.text.splitlines()[0]}] * 3), "This is copied from the source"),
        (changed(slides=[SLIDE | {"figure": "8.4%", "text": "Nine deliver."}] * 3), "“Nine” is not in the"),
        (changed(slides=GOOD["slides"][:2]), "There are 2 slides instead of three"),
        (changed(slides=[{"figure": "", "title": "T" * 46, "text": "Text."}] * 3), "is longer than 45"),
        (changed(openings=["61.0% deliver! 🥖"]), "An opening contains one of"),
        (
            changed(openings=["In Norland it is 61.0%."], body="There, 61.0% do it."),
            "must not repeat a figure",
        ),
    ],
)
def test_the_model_hears_what_is_wrong_and_may_repair_it(bad, why):
    model = Scripted(bad, GOOD)
    assert write(model, IDEA, Voice(), MASTODON).tries == 2
    assert why in model.heard[1]
    with pytest.raises(NotGoodEnough, match=why.replace("?", r"\?")):
        write(Scripted(bad, bad, bad), IDEA, Voice(), MASTODON)


def test_there_is_more_room_on_linkedin():
    long = changed(body="Bread is on its way. " * 60)
    assert write(Scripted(long), IDEA, Voice(), LINKEDIN).tries == 1
    with pytest.raises(NotGoodEnough):
        write(Scripted(long, long, long), IDEA, Voice(), MASTODON)


def test_mastodon_counts_every_link_as_23_characters():
    assert MASTODON.length("See https://example.org/" + "a" * 300) == 4 + 23


@pytest.mark.parametrize("sample", Recorded().samples, ids=lambda sample: sample["title"][:30])
def test_the_recorded_posts_pass(sample):
    idea = Idea(1, sample["url"], sample["title"], sample["text"], sample["source"])
    draft = write(Recorded(), idea, Voice(), MASTODON)
    assert MASTODON.length(draft.text) <= MASTODON.limit
