"""The whole program without a single key: python -m lab

The model's answers are recorded, the network is pretended, and the clock runs sixty times faster, so that an
hour with one post in it passes in a minute.
"""

import os
import shutil
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from datetime import time as at

import uvicorn

from lab.networks import PretendMastodon
from lab.samples import Recorded
from lab.server import serve
from publish_once.desk import desk
from publish_once.networks.mastodon import Mastodon
from publish_once.program import Program
from publish_once.settings import Settings
from publish_once.store import Store

FOLDER = "data/lab"
FASTER = 60


def main() -> None:
    started = datetime.now(UTC)

    def clock() -> datetime:
        return started + (datetime.now(UTC) - started) * FASTER

    shutil.rmtree(FOLDER, ignore_errors=True)
    store, model = Store(FOLDER), Recorded()
    for number, sample in enumerate(model.samples):
        found = started - timedelta(minutes=number)
        store.add_idea(sample["url"], sample["title"], sample["text"], sample["source"], found)

    pretend = PretendMastodon(clock)
    host = os.environ.get("HOST", "127.0.0.1")
    serve(pretend, host, 8001)
    every_hour = tuple(at(hour) for hour in range(24))
    settings = replace(Settings.read(), times=every_hour, network="mastodon", feeds={})
    program = Program(settings, store, Mastodon(pretend.home, "secret"), model, clock=clock)
    for job in (program.publish, program.prepare):
        threading.Thread(target=again_and_again, args=(job,), daemon=True).start()

    print("Desk     http://127.0.0.1:8000\nNetwork  http://127.0.0.1:8001\nAn hour passes in a minute.")
    uvicorn.run(desk(program), host=host, port=8000, log_level="warning")


def again_and_again(job) -> None:
    while True:
        job()
        time.sleep(0.3)


if __name__ == "__main__":
    main()
