"""Draws the slides of a post in a real browser: pictures for Mastodon, one PDF for LinkedIn."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGE = Path(__file__).parent / "slides" / "slides.html"
WIDTH, HEIGHT = 1080, 1350


class DoesNotFit(Exception):
    """A text is too long for its slide, even in the smallest size."""


@dataclass(frozen=True)
class Drawing:
    pictures: list[bytes]
    pdf: bytes


def draw(opening: str, slides: Sequence[dict], source: str, day: date, ink: int) -> Drawing:
    """`ink` chooses the colours, so that two posts in a row do not look the same."""
    carousel = {
        "slides": [{"title": opening}, *slides],
        "source": source,
        "date": [f"{day:%d %b}".upper(), f"{day:%Y}"],
        "ink": ink,
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
            page.goto(PAGE.as_uri())
            for number, fits in enumerate(page.evaluate("carousel => show(carousel)", carousel), 1):
                if not fits:
                    raise DoesNotFit(f"The text of slide {number} is too long.")
            pictures = [slide.screenshot() for slide in page.locator(".slide").all()]
            pdf = page.pdf(width=f"{WIDTH}px", height=f"{HEIGHT}px", print_background=True)
            return Drawing(pictures, pdf)
        finally:
            browser.close()
