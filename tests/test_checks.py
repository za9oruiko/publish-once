"""What code notices in a text that a language model has written, and what it does not."""

import itertools

import pytest

from publish_once.checks import copied, evidence, figures, invented, soon_wrong, worn

SOURCE = """EU exports of services reached €1 632 billion in 2025, up from €1,504.5 billion.
Solar was the main source (44.2%), up by 5.7 percentage points. Three countries took half of it.
In the third quarter 4.38 million people were counted."""


@pytest.mark.parametrize("text", ["1 632", "1,632", "1.632", "1632", "1\u202f632", "1\u00a0632"])
def test_one_number_in_every_spelling(text):
    assert [figure.number for figure in figures(f"It was {text} billion.")] == ["1632"]


@pytest.mark.parametrize(
    ("text", "number", "unit"),
    [
        ("44.2%", "44.2", "%"),
        ("44,2 percent", "44.2", "%"),
        ("5.7 percentage points", "5.7", "percentage point"),
        ("€7.6 billion", "7.6", "billion€"),
        ("7.6 billion euros", "7.6", "billion€"),
        ("$5m", "5", "million$"),
        ("5 bn US dollars", "5", "billion$"),
        ("3 square kilometres", "3", "km²"),
        ("2.0%", "2", "%"),
        ("5 m", "5", "m"),
        ("40 GWh", "40", "GWh"),
        ("40 t", "40", "tonne"),
        ("a 10-year plan", "10", "year"),
        ("twenty-seven", "27", ""),
        ("a billion", "1", "billion"),
        ("in 2025 euro area exports", "2025", ""),
        ("often a tenant", None, None),
        ("1,504.5 billion", "1504.5", "billion"),
        ("12 percentages", "12", ""),
        ("1.6", "1.6", ""),
    ],
)
def test_a_number_and_its_unit(text, number, unit):
    if number is None:
        assert not figures(text)
        return
    assert [(figure.number, f"{figure.scale}{figure.unit}") for figure in figures(text)] == [(number, unit)]


@pytest.mark.parametrize(
    "text",
    [
        "Services brought in €1,632 billion in 2025.",
        "Solar gave 44.2 percent, and three countries took half.",
        "In the third quarter it was 4.38 million.",
        "One source leads.",
        "The two largest exporters lead, before 3 countries.",
        "Exports reached 1,632 billion euros.",
    ],
)
def test_what_the_source_says_may_be_said(text):
    assert not invented(text, SOURCE)


@pytest.mark.parametrize(
    "text",
    [
        "Solar gave 44.3%.",  # another figure
        "Solar gave 45%.",  # rounded
        "Solar gave 44.2 billion.",  # another unit
        "Exports rose by 128 billion.",  # calculated
        "Exports doubled.",
        "One in three people was counted.",
        "Nearly four million people were counted.",
        "Services brought in €1,632.",  # a billion times less
        "Services brought in $1,632 billion.",
        "Seven countries took it.",
        "A billion people were counted.",
        "Millions were counted.",
        "One fifth was solar.",
    ],
)
def test_what_the_source_does_not_say(text):
    assert invented(text, SOURCE)


@pytest.mark.parametrize(
    ("text", "source", "same"),
    [
        ("It rose by a third.", "It rose by one third.", True),
        ("It rose by a third.", "It rose by a fifth.", False),
        ("It rose by a fourth.", "It rose by a third.", False),
        ("A third of all firms use it.", "Firms are asked every third year.", False),
        ("Every third firm uses it.", "It rose for a third year.", False),
        ("It rose for a fourth consecutive month.", "It rose, for the fourth month in a row.", True),
        ("One in five uses it.", "1 out of every 5 uses it.", True),
        ("One in five uses it.", "One in six uses it.", False),
        ("In Q3 2026 it fell.", "It fell in the third quarter of 2026.", True),
        ("In the second quarter it fell.", "It fell in 2026Q3.", False),
        ("Quarter of all firms use it.", "In the third quarter of 2026 more firms use it.", False),
        ("Quarter of all firms use it.", "It is used by one quarter of all firms.", True),
        ("It fell by a quarter.", "It fell.", False),
        ("Several million use it.", "Millions use it.", True),
        ("Several million use it.", "Several thousand use it.", False),
        ("Every third firm uses it.", "Firms use it.", False),
        ("Twice as many use it.", "They meet twice a year.", False),
        ("They meet twice every year.", "They meet twice a year.", True),
        ("It was 5% in the same quarter of 2025.", "In the third quarter of 2025 it was 5%.", True),
        ("In 2025 in 12 states it rose.", "It rose in 12 states in 2025.", True),
    ],
)
def test_a_figure_without_a_number(text, source, same):
    assert bool(invented(text, source)) != same


def test_no_figure_passes_for_another_one():
    """Wherever it stands. “90 000 in 12 months” once passed for “30 000”, because both end like “0 in 12”."""
    amounts = ["5", "9", "10", "60", "500", "30 000", "90,000", "1.5", "2.5 million", "7.5 million", "half"]
    amounts += ["1 in 10", "3 in 10", "1 in 10 000", "1 in 10,500", "one third", "a quarter of", "twice"]
    places = [
        "It was {}.",
        "It was {} in 12 months.",
        "It rose by {} in 27 states.",
        "Of 40, {} in 2025 went.",
    ]
    for place, (ours, theirs) in itertools.product(places, itertools.permutations(amounts, 2)):
        assert invented(place.format(ours), place.format(theirs)), (place, ours, theirs)
        assert not invented(place.format(ours), place.format(ours))


def test_a_wrong_word_around_a_right_figure_passes():
    """Claude Haiku 5.5 wrote it on 24 December 2026. 44.2% is not most, so a person reads every post."""
    assert not invented("Solar now supplies most of it, 44.2%.", SOURCE)


def test_every_figure_leads_to_its_sentence():
    source = "Vietnam sent 3% of the toys. The United Kingdom took 3% of the games."
    text = "3% of the games went to the United Kingdom, 9% to Peru."
    assert evidence(text, source) == [
        {"sentence": "The United Kingdom took 3% of the games.", "marks": [(24, 26)]}
    ]
    assert invented(text, source) == ["“9%” is not in the source"]


def test_the_model_hears_which_unit_is_right():
    assert invented("It is 40 GW.", "It is 40 MW.") == ["“40 GW” is not in the source, only “40 MW”"]


def test_how_much_is_copied():
    source = "The Commission has today designated the first gatekeepers for cloud computing services."
    ours = "Cloud has news. The first gatekeepers for cloud computing were named."
    assert copied(ours, source) == "the first gatekeepers for cloud computing"
    assert copied("Nothing in common", source) == ""


def test_worn_phrases():
    assert worn("Unlock seamless growth") and not worn("The lock on the door is seamed")


def test_today_is_another_day_when_the_post_goes_out():
    assert soon_wrong("Today's decision") and soon_wrong("It rose last year.")
    assert not soon_wrong("It rose in 2025.")
