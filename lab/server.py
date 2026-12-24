"""The pretend Mastodon behind a real address, with a page that shows what a stranger sees."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

from lab.networks import Killed, PretendMastodon, Trouble

HERE = Path(__file__).parent
WEB = (HERE / "web", HERE.parent / "publish_once" / "web")
KINDS = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
    ".svg": "image/svg+xml", ".woff2": "font/woff2",
}  # fmt: skip


def serve(pretend: PretendMastodon, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """Starts in the background. The server knows its port."""

    class Handler(BaseHTTPRequestHandler):
        lock = threading.Lock()

        def do_GET(self):
            if self.path == "/feed":
                return self.reply(200, json.dumps(feed(pretend)).encode(), "application/json")
            name = self.path.strip("/")
            if picture := pretend.contents.get(name.removesuffix(".png")):
                return self.reply(200, picture, "image/png")
            for folder in WEB:
                page = folder / (name or "index.html")
                if page.parent == folder and page.is_file():
                    return self.reply(200, page.read_bytes(), KINDS[page.suffix])
            return self.pass_on()

        def do_POST(self):
            if self.path == "/trouble":
                pretend.trouble.clear()
                if name := json.loads(self.body())["trouble"]:
                    pretend.trouble.append(Trouble[name])
                return self.reply(204, b"", "text/plain")
            return self.pass_on()

        def pass_on(self):
            url = f"http://{self.headers['Host']}{self.path}"
            request = httpx.Request(self.command, url, headers=dict(self.headers), content=self.body())
            try:
                with self.lock:
                    answer = pretend.transport.handle_request(request)
            except (httpx.HTTPError, Killed):
                self.close_connection = True  # the line goes dead, without an answer
                return None
            return self.reply(answer.status_code, answer.read(), answer.headers.get("Content-Type", ""))

        def body(self) -> bytes:
            return self.rfile.read(int(self.headers.get("Content-Length", 0)))

        def reply(self, status: int, content: bytes, kind: str):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    pretend.home = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def feed(pretend: PretendMastodon) -> dict:
    return {
        "troubles": {trouble.name: trouble.value for trouble in Trouble if trouble.name[:6] != "KILLED"},
        "next": pretend.trouble[0].name if pretend.trouble else "",
        "posts": [
            {
                "text": post.text,
                "at": post.at.isoformat(),
                "files": [{"name": f"{name}.png", "alt": pretend.alts[name]} for name in post.media],
            }
            for post in pretend.posts()[:20]
        ],
    }
