"""The same questions to real servers. Without one there is nobody to ask, and the tests are skipped.

GOTOSOCIAL is the folder with the program and its web files, unpacked from an official release.
MASTODON is the address of a running server, MASTODON_TOKEN the key to an account: see tests/mastodon.
"""

import os
import re
import secrets
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from lab.loops import try_three_times
from lab.simulate import Clock
from publish_once.networks.mastodon import Mastodon
from publish_once.publish import Publisher
from publish_once.store import File, Store

SERVERS = [name for name in ("GOTOSOCIAL", "MASTODON") if os.environ.get(name)]
PASSWORD = secrets.token_hex(16)
PIXEL = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63fccfc0500f"
    "000485018084a98c210000000049454e44ae426082"
)


@dataclass(frozen=True)
class Server:
    url: str
    token: str
    knows_keys: bool

    @property
    def api(self) -> httpx.Client:
        return httpx.Client(base_url=self.url, headers={"Authorization": f"Bearer {self.token}"}, timeout=30)

    def copies(self, start: str) -> int:
        me = self.api.get("/api/v1/accounts/verify_credentials").json()["id"]
        posts = self.api.get(f"/api/v1/accounts/{me}/statuses").json()
        return sum(f">{start}" in post["content"] for post in posts)


@pytest.fixture(scope="module", params=SERVERS)
def server(request, tmp_path_factory):
    if request.param == "MASTODON":
        yield Server(os.environ["MASTODON"], os.environ["MASTODON_TOKEN"], knows_keys=True)
        return
    folder, home = os.environ["GOTOSOCIAL"], tmp_path_factory.mktemp("gotosocial")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    settings = {
        "HOST": f"localhost:{port}", "PROTOCOL": "http", "BIND_ADDRESS": "127.0.0.1", "PORT": str(port),
        "DB_TYPE": "sqlite", "DB_ADDRESS": str(home / "db"), "STORAGE_LOCAL_BASE_PATH": str(home / "files"),
        "WEB_TEMPLATE_BASE_DIR": f"{folder}/web/template/", "WEB_ASSET_BASE_DIR": f"{folder}/web/assets/",
        "LETSENCRYPT_ENABLED": "false", "ADVANCED_RATE_LIMIT_REQUESTS": "0", "LOG_LEVEL": "error",
    }  # fmt: skip
    env = {f"GTS_{name}": value for name, value in settings.items()}
    program = str(Path(folder) / "gotosocial")
    running = subprocess.Popen([program, "server", "start"], env=env, stdout=subprocess.DEVNULL)
    url = f"http://localhost:{port}"
    for _ in range(300):
        try:
            if httpx.get(f"{url}/readyz").is_success:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    account = ["--username", "robin", "--email", "robin@example.org", "--password", PASSWORD]
    subprocess.run(
        [program, "admin", "account", "create", *account], env=env, check=True, capture_output=True
    )
    yield Server(url, sign_in(url), knows_keys=False)
    running.kill()
    running.wait()


def sign_in(url: str) -> str:
    """The way a person does it."""
    place = {"redirect_uri": "urn:ietf:wg:oauth:2.0:oob", "scope": "read write"}
    new = {"client_name": "test", "redirect_uris": place["redirect_uri"], "scopes": place["scope"]}
    with httpx.Client(base_url=url, follow_redirects=True, timeout=30) as web:
        app = web.post("/api/v1/apps", data=new).json()
        me = {"client_id": app["client_id"], **place}
        web.get("/oauth/authorize", params=me | {"response_type": "code"})
        web.post("/auth/sign_in", data={"username": "robin@example.org", "password": PASSWORD})
        code = re.search(r"code=([\w-]+)", str(web.post("/oauth/authorize").url))[1]
        me |= {"client_secret": app["client_secret"], "grant_type": "authorization_code", "code": code}
        return web.post("/oauth/token", data=me).json()["access_token"]


@pytest.fixture
def line(server):
    """A line to the server that can swallow the answer to a new post. The server has the post by then."""

    class Line(BaseHTTPRequestHandler):
        swallow = 0

        def do_GET(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            headers = {
                name: self.headers[name] for name in self.headers if name not in ("Host", "Connection")
            }
            answer = httpx.request(self.command, server.url + self.path, headers=headers, content=body)
            if self.path == "/api/v1/statuses" and Line.swallow and answer.is_success:
                Line.swallow -= 1
                self.close_connection = True
                return
            self.send_response(answer.status_code)
            self.send_header("Content-Type", answer.headers.get("Content-Type", ""))
            self.send_header("Content-Length", str(len(answer.content)))
            self.end_headers()
            self.wfile.write(answer.content)

        do_POST = do_GET

        def log_message(self, *_):
            pass

    proxy = ThreadingHTTPServer(("127.0.0.1", 0), Line)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    Line.url = f"http://127.0.0.1:{proxy.server_port}"
    yield Line
    proxy.shutdown()


def approved(store: Store, clock: Clock, text: str, pictures: int = 0):
    files = tuple(File(store.keep(PIXEL + bytes([n]), "png"), f"Picture {n}") for n in range(pictures))
    post = store.add("mastodon", text, files, clock())
    return store.change(post, clock(), "Approved.", state="approved", slot=clock())


def test_one_post_although_the_answer_gets_lost(server, line, tmp_path):
    clock = Clock(datetime.now(UTC))
    store, line.swallow = Store(tmp_path), 2
    text = "Once & for all: 20 % <really> #büro\n\nhttps://example.org/a/very/long/path?x=1&y=2 “quoted”"
    post = approved(store, clock, text, pictures=4)
    for _ in range(12):
        Publisher(store, Mastodon(line.url, server.token), clock).round()
        clock.forward(minutes=1)
    done = store.post(post.id)
    assert done.state == "live", [event["note"] for event in store.events(post.id)]
    assert done.url.startswith(server.url)
    assert server.copies("Once") == 1
    assert "It is up. Only the answer had got lost." in [event["note"] for event in store.events(post.id)]


def test_the_usual_loop_depends_on_the_server(server, line, tmp_path):
    """The same three requests with the same key: Mastodon recognises it, GoToSocial posts three times."""
    line.swallow = 2
    post = approved(Store(tmp_path), Clock(datetime.now(UTC)), "Usual loop.")
    assert try_three_times(Mastodon(line.url, server.token), post) == "published"
    assert server.copies("Usual loop.") == (1 if server.knows_keys else 3)


def test_a_stranger_does_not_see_a_private_post(server, tmp_path):
    order = {"status": "For friends.", "visibility": "private"}
    private = server.api.post("/api/v1/statuses", json=order).json()
    clock, store = Clock(datetime.now(UTC)), Store(tmp_path)
    post = approved(store, clock, "For friends.")
    post = store.change(post, clock(), "About to send it.", state="sending", sent_at=clock())
    post = store.change(post, clock(), "Taken.", state="accepted", remote=private["id"], url=private["url"])
    assert not Mastodon(server.url, server.token).is_public(post)
