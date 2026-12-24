"""The slides, drawn in a real browser."""

import re
import struct
from datetime import date

import pytest

from publish_once.drawing import HEIGHT, WIDTH, DoesNotFit, draw
from publish_once.writer import OPENING, SLIDE_ROOM

SLIDE = {"figure": "44.2%", "title": "Solar leads", "text": "More than any other source."}
TODAY = date(2026, 12, 24)


def cut(text: str, room: int) -> str:
    return (text * 9)[:room].strip()


def test_four_pictures_and_one_pdf():
    drawing = draw("In Latvia it is 96.9%, in Malta 13.5%.", [SLIDE] * 3, "Eurostat", TODAY, ink=1)
    assert [struct.unpack(">II", picture[16:24]) for picture in drawing.pictures] == [(WIDTH, HEIGHT)] * 4
    assert drawing.pdf.startswith(b"%PDF") and re.search(rb"/Count 4\b", drawing.pdf)


@pytest.mark.parametrize("text", ["Renewable electricity generation ", "Wettbewerbsfähigkeit und Wachstum "])
def test_the_longest_texts_that_the_writer_lets_through(text):
    longest = {part: cut(text, room) for part, room in SLIDE_ROOM.items()} | {"figure": "1 632.55 billion"}
    slides = [longest, longest | {"figure": ""}, longest]
    draw(cut(text, OPENING), slides, "European Commission", TODAY, ink=2)


@pytest.mark.parametrize("figure", ["44.2%", ""])
def test_a_text_that_does_not_fit_is_not_cut_off(figure):
    slide = SLIDE | {"figure": figure, "text": "word " * 150}
    with pytest.raises(DoesNotFit, match="slide 2"):
        draw("Short.", [slide] * 3, "Eurostat", TODAY, ink=3)
