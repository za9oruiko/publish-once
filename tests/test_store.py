"""What is written down stays, and nobody gets the same thing twice."""

import itertools
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from lab.simulate import START
from publish_once.store import NEXT, File, Store, Twin


def test_what_happened_cannot_be_changed(shop):
    shop.approved()
    for order in ("update events set note = 'It went well.'", "delete from events"):
        with pytest.raises(sqlite3.IntegrityError, match="stays written down"):
            shop.store.db.execute(order)


def test_a_post_moves_only_along_the_known_ways(build):
    shop = build()
    post = shop.store.add("mastodon", "A post.", (), shop.clock())
    for state, then in itertools.permutations(NEXT, 2):
        shop.store.db.execute("update posts set state = ? where id = ?", [state, post.id])
        post = shop.store.post(post.id)
        if then in NEXT[state]:
            assert shop.store.change(post, shop.clock(), "Moved.", state=then).state == then
        else:
            with pytest.raises(ValueError, match="cannot go"):
                shop.store.change(post, shop.clock(), "Moved.", state=then)


def test_no_way_leads_from_sending_back_to_sending():
    """The rule that everything else stands on: after a request, the program looks or asks before the next.

    Only one way back skips the question, `sending` to `approved`. It is for a network that has certainly
    posted nothing.
    """
    assert [state for state, following in NEXT.items() if "sending" in following] == ["approved"]


def test_the_same_post_is_not_written_twice(shop):
    shop.store.add(shop.network.name, "Once.", (), shop.clock())
    with pytest.raises(Twin):
        shop.store.add(shop.network.name, "Once.", (), shop.clock())


def test_the_same_file_has_one_name_and_another_file_another(shop):
    names = [shop.store.keep(content, "png") for content in (b"one", b"one", b"two")]
    assert names[0] == names[1] != names[2]
    assert len(list((shop.store.folder / "files").iterdir())) == 2


def test_a_picture_is_there_completely_or_not_at_all(shop, monkeypatch):
    """The program dies while it writes one down, and starts again."""
    write = Path.write_bytes

    def dies(path, content):
        write(path, content[:3])
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Path, "write_bytes", dies)
        shop.store.keep(b"picture", "png")
    name = shop.store.keep(b"picture", "png")
    assert (shop.store.folder / "files" / name).read_bytes() == b"picture"


def test_what_is_written_down_survives_a_power_cut(tmp_path):
    """As far as SQLite can promise it: 2 means full, and a Mac needs fullfsync on top."""
    store = Store(tmp_path)
    told = [store.db.execute(f"pragma {name}").fetchone()[0] for name in ("synchronous", "fullfsync")]
    assert told == [2, 1]


def test_an_idea_is_given_away_once(tmp_path):
    store = Store(tmp_path, durable=False)
    for number in range(40):
        assert store.add_idea(f"https://example.org/{number}", "Title", "Text", "Source", START)
    assert not store.add_idea("https://example.org/1", "Title", "Text", "Source", START)
    with ThreadPoolExecutor(8) as workers:
        taken = list(workers.map(lambda _: store.take_idea(), range(50)))
    numbers = [idea.id for idea in taken if idea]
    assert len(numbers) == len(set(numbers)) == 40


def test_another_alt_text_is_another_post(shop):
    name = shop.store.keep(b"picture", "png")
    posts = [shop.store.add(shop.network.name, "Text.", (File(name, alt),), shop.clock()) for alt in "ab"]
    assert posts[0].hash != posts[1].hash
