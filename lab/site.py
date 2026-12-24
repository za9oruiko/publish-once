"""Builds the page that lets a reader break things: python -m lab.site <folder>

What it shows is made from the code as it stands: the stories, the counts, and the slides.
"""

import json
import shutil
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from lab import simulate, stories
from lab.samples import Recorded
from publish_once.desk import WEB, proof
from publish_once.networks.mastodon import Mastodon
from publish_once.program import Program
from publish_once.settings import Settings
from publish_once.store import Store

HERE = Path(__file__).parent.parent
SHARED = ("style.css", "parts.js", "icon.svg", "archivo-latin.woff2", "archivo-latin-ext.woff2", "OFL.txt")


def counts(posts: int) -> dict:
    told = {}
    for (network, way), counted in simulate.everything(posts).items():
        if way != "Try once":
            told.setdefault(network, {})["careful" if way == "publish-once" else "usual"] = counted
    return told


def posts(target: Path) -> list[dict]:
    """The recorded posts, checked and drawn again by the program itself."""
    model, now = Recorded(), datetime.now(UTC)
    settings = replace(Settings.read(HERE / "settings.toml"), drafts=len(model.samples))
    with TemporaryDirectory() as folder:
        store = Store(folder)
        program = Program(settings, store, Mastodon("https://social.example", ""), model)
        for sample in model.samples:
            store.add_idea(sample["url"], sample["title"], sample["text"], sample["source"], now)
        program.write()
        shutil.copytree(store.folder / "files", target, dirs_exist_ok=True)
        return [
            {"text": post.text, "files": [vars(file) for file in post.files], **proof(store, post)}
            for post in store.posts("draft")
        ]


def build(target: Path, simulated: int = 10_000) -> None:
    shutil.copytree(HERE / "site", target, dirs_exist_ok=True)
    for name in SHARED:
        shutil.copy(str(WEB / name), target)
    data = {
        "stories": stories.everything(),
        "simulated": simulated,
        "counts": counts(simulated),
        "posts": posts(target),
    }
    (target / "data.json").write_text(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
