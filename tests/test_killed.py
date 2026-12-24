"""The program is killed for real, with SIGKILL, while its request is on the way."""

import subprocess
import sys
import threading
import time
from datetime import UTC, datetime

import httpx
import pytest

from lab.networks import PretendMastodon
from lab.server import serve
from publish_once.store import File, Store

WORKER = """
import sys, time
from datetime import timedelta
from publish_once import publish
from publish_once.networks.mastodon import Mastodon
from publish_once.store import Store

publish.SETTLED = timedelta(seconds=1)
publisher = publish.Publisher(Store(sys.argv[1]), Mastodon(sys.argv[2], "secret"))
while True:
    publisher.round()
    time.sleep(0.05)
"""


@pytest.fixture
def network():
    pretend = PretendMastodon(lambda: datetime.now(UTC), knows_keys=False)
    server = serve(pretend)
    yield pretend
    server.shutdown()


@pytest.fixture
def start(tmp_path, network):
    workers = []

    def started() -> subprocess.Popen:
        workers.append(subprocess.Popen([sys.executable, "-c", WORKER, str(tmp_path), network.home]))
        return workers[-1]

    yield started
    for worker in workers:
        worker.kill()
        worker.wait()


@pytest.mark.parametrize("moment", ["upload", "before", "after"])
def test_killed_and_started_again(tmp_path, network, start, moment):
    arrived, dead = threading.Event(), threading.Event()
    publish, add_file = network._publish, network._add_file

    def hold():
        if not arrived.is_set():
            arrived.set()
            dead.wait()

    def during():
        if moment == "before" and not arrived.is_set():
            hold()
            raise httpx.ReadTimeout("The program is gone, and so is its request.")

    def published(*order):
        post = publish(*order)
        if moment == "after":
            hold()
        return post

    def added(request):
        if moment == "upload":
            hold()
        return add_file(request)

    network.during, network._publish, network._add_file = during, published, added

    store = Store(tmp_path)
    post = store.add("mastodon", "Once.", (File(store.keep(b"x", "png"), "A picture"),), datetime.now(UTC))
    store.change(post, datetime.now(UTC), "Approved.", state="approved", slot=datetime.now(UTC))
    first = start()
    assert arrived.wait(10)
    first.kill()
    first.wait()
    dead.set()
    start()
    until = time.monotonic() + 15
    while store.post(post.id).state != "live" and time.monotonic() < until:
        time.sleep(0.05)
    assert store.post(post.id).state == "live"
    assert [seen.text for seen in network.posts()] == ["Once."]
    notes = [event["note"] for event in store.events(post.id)]
    assert ("The program stopped in the middle of sending." in notes) == (moment != "upload")
