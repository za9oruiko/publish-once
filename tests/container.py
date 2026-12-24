"""Asks the lab from outside, as a reader would: python3 tests/container.py, while `python -m lab` runs."""

import json
import time
import urllib.request

DESK, NETWORK = "http://127.0.0.1:8000", "http://127.0.0.1:8001"


def ask(url: str, order: dict | None = None) -> dict:
    body = json.dumps(order).encode() if order else None
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        return json.loads(reply.read() or "{}")


def wait(for_what: str, ready) -> object:
    for _ in range(240):
        if found := ready():
            return found
        time.sleep(0.5)
    raise SystemExit(f"Waited two minutes for {for_what}.")


ask(f"{NETWORK}/trouble", {"trouble": "ANSWER_LOST"})
draft = wait("a draft", lambda: ask(f"{DESK}/posts")["drafts"])[0]
ask(f"{DESK}/posts/{draft['id']}/approve", {"seen": draft["hash"]})
done = wait("the post", lambda: [post for post in ask(f"{DESK}/posts")["past"] if post["state"] == "live"])[0]
notes = [event["note"] for event in done["events"]]
print(*notes, sep="\n")
assert "It is up. Only the answer had got lost." in notes
seen = ask(f"{NETWORK}/feed")["posts"]
assert [post["text"] for post in seen] == [draft["text"]]
assert len(seen[0]["files"]) == 4
print("Readers see it once.")
