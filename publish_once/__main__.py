"""python -m publish_once serve | tick"""

import argparse
import logging
import os
import threading
import time
from collections.abc import Callable

from publish_once import settings
from publish_once.model import Model
from publish_once.program import Program
from publish_once.store import Store


def start() -> Program:
    told = settings.Settings.read()
    return Program(
        told,
        Store(os.environ.get("DATA", "data")),
        settings.network(told.network),
        Model.from_env(),
        os.environ.get("ALARM_URL"),
        os.environ.get("HEARTBEAT_URL"),
    )


def tick() -> None:
    """One round, for cron. Two at the same time do no harm."""
    program = start()
    # Upload, send, and only then wait for the model. The last round tells what went wrong meanwhile.
    for job in (program.publish, program.publish, program.prepare, program.publish):
        attempt(job)


def serve() -> None:
    """The desk at http://127.0.0.1:8000, and the work behind it."""
    import uvicorn

    from publish_once.desk import desk

    program = start()
    for job, seconds in ((program.publish, 20), (program.prepare, 600)):
        threading.Thread(target=forever, args=(job, seconds), daemon=True).start()
    uvicorn.run(desk(program), host=os.environ.get("HOST", "127.0.0.1"), port=8000, log_level="warning")


def attempt(job: Callable[[], None]) -> None:
    """A job that fails does not take the next one along."""
    try:
        job()
    except Exception:
        logging.exception(job.__name__)


def forever(job: Callable[[], None], seconds: int) -> None:
    while True:
        attempt(job)
        time.sleep(seconds)


def main() -> None:
    parser = argparse.ArgumentParser(prog="publish_once")
    commands = parser.add_subparsers(required=True)
    for command in (serve, tick):
        commands.add_parser(command.__name__, help=command.__doc__).set_defaults(run=command)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser.parse_args().run()


if __name__ == "__main__":
    main()
