"""Tests the tests. It breaks the program in one place after the other, and each time a test has to notice.

python -m tests.sabotage
"""

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).parent.parent
CORE = ["networks", "store", "plan", "publish", "killed"]
TESTS = {
    "publish.py": CORE,
    "networks/__init__.py": CORE,
    "networks/mastodon.py": CORE,
    "networks/linkedin.py": CORE,
    "store.py": [*CORE, "program"],
    "plan.py": ["plan", "desk", "publish"],
    "watch.py": ["watch"],
    "checks.py": ["checks", "writer"],
    "writer.py": ["writer"],
    "program.py": ["program"],
    "__main__.py": ["program"],
    "desk.py": ["desk"],
    "web/desk.js": ["desk"],
}
# What is broken, and the line before and after.
DAMAGE = {
    "publish.py": [
        ("A post is sent before its slot", "elif self.clock() >= post.slot:", "elif True:"),
        ("It is never too late for a post", "PATIENCE = timedelta(hours=3)", "PATIENCE = timedelta(days=3000)"),
        ("A lost answer counts as not sent", 'state="unsure", next_at=self.clock() + SETTLED)', 'state="approved")'),
        ("It looks before the request can have arrived", "next_at=self.clock() + SETTLED)", "next_at=self.clock())"),
        ("A killed program sends again without a look", 'middle of sending.", state="unsure")', 'middle of sending.", state="approved")'),
        ("A program at work is taken for dead", "sent_at=first, next_at=now + SETTLED", "sent_at=first, next_at=now"),
        ("A dead program is never noticed", "sent_at=first, next_at=now + SETTLED", "sent_at=first, next_at=now + 999 * SETTLED"),
        ("It sends after a long sleep", "if self.clock() > now + NAP:", "if False:"),
        ("Two posts are up, and nobody is told", "if sent and now.remote == sent.id:", "if sent and now.remote:"),
        ("A person is asked because another program could not look", "if now.version - post.version == now.tries - post.tries:", "if False:"),
        ("A post that was sent again meanwhile counts as untouched", "if now.version - post.version == now.tries - post.tries:", "if now.state == post.state:"),
        ("An answer after a long sleep does not count", "self._overtaken(post, sent)", "pass"),
        ("That no answer came after a long sleep does not count", "self._overtaken(post)", "pass"),
        ("What is planned again is sent without a look", "if not post.sent_at:", "if True:"),
        ("It does not ask whose post it is that looks almost the same", 'if self.network.shows_posts and not self.store.asked(post):', "if False:"),
        ("Nobody is asked where only a person can look", 'Please look yourself.", state="asking")', 'Please look yourself.", state="approved")'),
        ("It looks for ever", 'if post.state in ("unsure", "accepted") and in_vain:', "if False:"),
        ("One look in vain is enough after a night asleep", "post.tries >= IN_VAIN and ", ""),
        ("A person is asked half a day late", "IN_VAIN = 5", "IN_VAIN = 60"),
        ("Silence counts as seen", "            seen = False", "            seen = True"),
        ("The pauses grow without end", "min(15 * 2**tries, 600)", "15 * 2**tries"),
        ("The pauses do not grow", "tries=tries + 1)", "tries=1)"),
        ("A network that wants a pause while sending gets none", "wait = problem.wait or pause(tries)", "wait = pause(tries)"),
        ("A network that wants a pause while uploading gets none", 'getattr(problem, "wait", None)', "None"),
    ],
    "networks/__init__.py": [
        ("A server error counts as a no", "if status >= 500 or status == 408:", "if status == 408:"),
        ("Silence counts as not sent", 'raise Lost(f"The answer got lost ({type(error).__name__}).") from error', 'raise NotSent("") from error'),
    ],
    "networks/mastodon.py": [
        ("It does not recognise its own post", "without_spaces(theirs) == without_spaces(post.text)", "False"),
        ("15 % and 1.5 % are the same", "without_spaces(theirs) == without_spaces(post.text)", "letters(theirs) == letters(post.text)"),
        ("Almost the same counts as not there", "        if almost:", "        if False:"),
        ("It looks at one page only", 'page["max_id"] = statuses[-1]["id"]', "return"),
        ("It trusts the clock of the server", "CLOCKS_DIFFER = timedelta(days=1)", "CLOCKS_DIFFER = timedelta(hours=1)"),
        ("The request has no key", 'headers={"Idempotency-Key": post.hash},', "headers={},"),
        ("A login page counts as the post", "return start in without_spaces(html", "return True or start in without_spaces(html"),
        ("A page that is not there counts as the post", "except Refused:\n            return False", "except Refused:\n            return True"),
    ],
    "networks/linkedin.py": [
        ("A refused twin counts as a failure", "                return self._sent(first[1])\n            raise", "                pass\n            raise"),
    ],
    "store.py": [
        ("Two programs may move the same post", '" where id = ? and version = ?"', '" where id = ? and ? > 0"'),
        ("A changed picture goes out", 'if hashlib.sha256(content).hexdigest() != file.name.partition(".")[0]:', "if False:"),
        ("A changed text goes out", "if fingerprint(post.text, post.files) != post.hash:", "if False:"),
        ("A post that failed keeps its slot", "where state not in ('failed', 'missed', 'rejected')", "where state not in ('missed', 'rejected')"),
        ("A post that was rejected keeps its slot", "where state not in ('failed', 'missed', 'rejected')", "where state not in ('failed', 'missed')"),
        ("What was written down does not survive a power cut", "'full' if self.durable", "'normal' if self.durable"),
        ("The same on a Mac", "'on' if self.durable", "'off' if self.durable"),
        ("What a person has said counts for ever", "state in ('sending', 'asking') order", "state = 'asking' order"),
        ("Half a picture counts as a picture", "            unfinished.write_bytes(content)\n            unfinished.replace(path)", "            path.write_bytes(content)"),
        ("The log can be changed", "before update on events", "before update of id on events"),
        ("Two get the same idea", "\"update ideas set state = 'taken' where id =\"", "\"update ideas set state = 'new' where id =\""),
    ],
    "plan.py": [
        ("An approval holds for an unseen text", "if seen != post.hash:", "if False:"),
        ("Nine o'clock moves when the clocks change", "slot = datetime.combine(today + timedelta(days=day), at, self.zone).astimezone(UTC)", "slot = datetime.combine(today, at, self.zone).astimezone(UTC) + timedelta(days=day)"),
        ("The desk promises a slot that is taken", "if slot not in taken)", "if True)"),
        ("The slot of a post that is up counts as empty", 'states = set(NEXT) - {"failed", "missed", "rejected"}', 'states = {"approved"}'),
    ],
    "watch.py": [
        ("Nobody hears of a late post", 'unfinished = ["approved", "sending", "unsure",', 'unfinished = ["sending", "unsure",'),
        ("Nobody hears of a post that may be up", '"sending", "unsure",', '"sending",'),
        ("Nobody hears of a second question", "{post.note if post.state == 'asking' else ''}", ""),
        ("Nobody hears of a missed post", 'store.posts("asking", "failed", "missed",', 'store.posts("asking", "failed",'),
        ("Nobody hears of a post that strangers cannot see", '*(["accepted"] if network.shows_posts else [])]', "]"),
        ("Nobody hears of an empty slot", "if slot - now < NOTICE and slot not in taken:", "if False:"),
        ("Nobody hears of a source that has dried up", 'if now - feed["new_at"] > DRY:', "if False:"),
        ("Nobody hears that LinkedIn retires a version", "in network.warnings(now))", "in [])"),
        ("An alarm counts as told although nobody took it", "timeout=30).raise_for_status()", "timeout=30)"),
        ("An alarm gets lost with the connection", "            send(problem.text)\n            store.told(problem.key, now)", "            store.told(problem.key, now)\n            send(problem.text)"),
    ],
    "checks.py": [
        ("MW and GW are the same", 'return same and other.unit in ("", self.unit)', "return same"),
        ("Millions and billions are the same", "same = (self.number, self.scale) == (other.number, other.scale)", "same = self.number == other.number"),
        ("Half and twice are no figures", "if one_form(m[0]) not in said]", "if False]"),
        ("90 000 in 12 months and 30 000 in 12 months are the same", "(?<![\\d.,€$£])", ""),
        ("Whole sentences may be copied", "MAY_COPY = 9", "MAY_COPY = 900"),
    ],
    "writer.py": [
        ("A post may say today", "checks.soon_wrong(text) + ", ""),
        ("Nobody checks the slides", '(answer["body"], *map(on_slide, answer["slides"]))', '(answer["body"],)'),
        ("The body repeats the opening", "if facts(opening) & facts(body) or len(checks.copied(opening, body).split()) > 5:", "if False:"),
        ("A slide may be too long", "if len(slide[part]) > most:", "if False:"),
    ],
    "program.py": [
        ("Nobody can see why an idea was dropped", 'self.store.close(idea, "dropped", str(why))', 'self.store.close(idea, "written", "")'),
        ("An idea is lost with the connection", 'self.store.close(idea, "new", "")', 'self.store.close(idea, "dropped", "")'),
    ],
    "__main__.py": [
        ("A slow model holds the posts back", "(program.publish, program.publish, program.prepare, program.publish)", "(program.publish, program.prepare, program.publish)"),
        ("Without the sign of life no work is done", "        attempt(job)\n\n\ndef serve", "        job()\n\n\ndef serve"),
    ],
    "desk.py": [
        ("The desk decides on what has changed", "if post.hash != seen or post.state not in states:", "if post.state not in states:"),
        ("Other websites may decide", 'if request.method != "GET" and request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":', "if False:"),
        ("The desk answers under every name", 'allowed_hosts=["127.0.0.1", "localhost", "[::1]"]', 'allowed_hosts=["*"]'),
    ],
    "web/desk.js": [
        ("The old text can be approved while somebody writes a new one", 'holder.closest("article").classList.add("writing");', ""),
        ("What somebody writes vanishes when the draft is gone", "const made = [...gone, ", "const made = ["),
        ("What is open closes when something new appears", 'for (const id of open) document.getElementById(id)?.setAttribute("open", "");', ""),
        ("The focus gets lost when something new appears", "if (!active) return;", "return;"),
        ("The focus jumps to the approval of the next post", "?.querySelectorAll(CONTROLS)[order] ?? parent).focus();", " ?? parent).querySelectorAll(CONTROLS)[order]?.focus();"),
        ("The address that somebody has typed vanishes", ", input:not(:placeholder-shown))", ")"),
        ("A question that is answered stays on the page", "at(`#${id} textarea`) && ", ""),
        ("Nobody hears that the program does not answer", 'at("#told").textContent = "The program does not answer. Look again before you repeat it.";', ""),
    ],
}  # fmt: skip


def broken(file: str, before: str, after: str) -> str:
    text = (ROOT / "publish_once" / file).read_text()
    if text.count(before) != 1:
        raise SystemExit(f"{file} has changed, so this cannot be broken any more: {before}")
    return text.replace(before, after)


def first_failure(names: list[str], changed: dict[str, str]) -> str | None:
    """The first test that fails when these files of the program have another text."""
    with TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".*", "__pycache__", "out", "data", "docs"))
        for file, text in changed.items():
            (copy / "publish_once" / file).write_text(text)
        tests = [f"tests/test_{name}.py" for name in names]
        order = [sys.executable, "-m", "pytest", "-qx", "-p", "no:cacheprovider", *tests]
        run = subprocess.run(order, cwd=copy, capture_output=True, text=True, timeout=300)
        failed = [line.split(" - ")[0] for line in run.stdout.splitlines() if line.startswith("FAILED")]
        if run.returncode and not failed:
            raise SystemExit(f"The tests cannot even run:\n{run.stdout[-2000:]}{run.stderr[-2000:]}")
        return failed[0].removeprefix("FAILED tests/") if failed else None


def main() -> None:
    damage = [(what, file, broken(file, *lines)) for file, items in DAMAGE.items() for what, *lines in items]
    every = sorted({name for names in TESTS.values() for name in names})
    with ThreadPoolExecutor(os.cpu_count()) as workers:
        whole = workers.submit(first_failure, every, {})
        found = list(workers.map(lambda item: first_failure(TESTS[item[1]], {item[1]: item[2]}), damage))
    if whole.result():  # a test that always fails would notice everything
        raise SystemExit(f"{whole.result()} fails although nothing is broken.")
    for (what, *_), test in zip(damage, found, strict=True):
        print(f"{what}: {test or 'NOBODY NOTICES'}")
    print(f"{sum(map(bool, found))} of {len(found)} noticed")
    if not all(found):
        sys.exit(1)


if __name__ == "__main__":
    main()
