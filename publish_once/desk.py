"""The desk: a page where a person reads every post before it goes out."""

from importlib.resources import files
from itertools import islice
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from publish_once import checks
from publish_once.drawing import DoesNotFit
from publish_once.program import Program
from publish_once.store import NEXT, Changed, Post, Store, Twin
from publish_once.watch import WORDS
from publish_once.writer import on_slide

WEB = files("publish_once") / "web"
POLICY = "default-src 'self'; img-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"


class Decision(BaseModel):
    seen: str  # the fingerprint of what the person had on the screen


class Text(Decision):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class Place(Decision):
    url: Annotated[str, Field(pattern="^https?://")] | None = None


def proof(store: Store, post: Post) -> dict:
    """Where every figure of the text and the slides stands in the source."""
    idea = store.idea(post.idea)
    source = f"{idea.title}\n{idea.text}" if idea else ""
    body = post.text.rpartition("\n\nSource:")[0] or post.text
    everything = "\n".join([body, *map(on_slide, post.evidence.get("slides", []))])
    return {"proofs": checks.evidence(everything, source), "unknown": checks.invented(everything, source)}


def desk(program: Program) -> FastAPI:
    app = FastAPI(title="publish-once", docs_url=None, redoc_url=None)
    # The desk has no login, it is for the person at this computer. So it answers only under a local name,
    # and it takes no orders that another website puts into the browser.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method != "GET" and request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return JSONResponse({"detail": "Only the desk itself may decide."}, 403)
        reply = await call_next(request)
        reply.headers["Content-Security-Policy"] = POLICY
        reply.headers["X-Content-Type-Options"] = "nosniff"
        return reply

    store, plan = program.store, program.plan

    def find(number: int, seen: str, *states: str) -> Post:
        post = store.post(number)
        if post is None:
            raise HTTPException(404, "There is no such post.")
        if post.hash != seen or post.state not in states:
            raise HTTPException(409, "The post has changed in the meantime. Please look again.")
        return post

    def done(post: Post | None) -> dict:
        if post is None:
            raise HTTPException(409, "The post has changed in the meantime. Please look again.")
        return shown(post)

    def shown(post: Post) -> dict:
        return {
            "id": post.id,
            "hash": post.hash,
            "state": post.state,
            "note": post.note,
            "slot": post.slot,
            "text": post.text,
            "url": post.url,
            "files": [{"name": file.name, "alt": file.alt} for file in post.files],
            "evidence": post.evidence,
            "events": store.events(post.id),
        }

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(str(WEB / "index.html"))

    @app.get("/health")
    def health() -> dict:
        return {"network": program.network.name, "ideas": len(store.ideas())}

    @app.get("/posts")
    def posts() -> dict:
        now, network = program.clock(), plan.network
        planned = {post.slot: shown(post) for post in store.posts("approved", network=network)}
        begun = set(NEXT) - {"draft", "approved"}
        past = [post for post in store.posts(*begun, network=network) if post.slot]
        return {
            "network": network,
            "zone": str(plan.zone),
            "ideas": len(store.ideas()),
            # What a person is asked has a card of its own.
            "problems": [each.text for each in program.problems() if WORDS["asking"] not in each.key],
            "drafts": [shown(post) | proof(store, post) for post in store.posts("draft", network=network)],
            "asking": [shown(post) for post in store.posts("asking", network=network)],
            "late": [post for slot, post in planned.items() if slot <= now],
            "plan": [
                {"slot": slot, "post": planned.get(slot)} for slot in islice(plan.slots(now, days=366), 6)
            ],
            "free": plan.free(now),
            "past": [shown(post) for post in past[::-1][:30]],
        }

    @app.post("/posts/{number}/approve")
    def approve(number: int, decision: Decision) -> dict:
        return done(plan.approve(find(number, decision.seen, "draft"), decision.seen, program.clock()))

    @app.post("/posts/{number}/reject")
    def reject(number: int, decision: Decision) -> dict:
        post = find(number, decision.seen, "draft", "failed", "missed")
        return done(store.change(post, program.clock(), "Rejected.", state="rejected"))

    @app.post("/posts/{number}/back")
    def take_back(number: int, decision: Decision) -> dict:
        post = find(number, decision.seen, "approved")
        return done(store.change(post, program.clock(), "Taken back.", state="draft", slot=None, media=None))

    @app.post("/posts/{number}/again")
    def again(number: int, decision: Decision) -> dict:
        return done(plan.again(find(number, decision.seen, "failed", "missed", "asking"), program.clock()))

    @app.post("/posts/{number}/found")
    def found(number: int, place: Place) -> dict:
        post = find(number, place.seen, "asking")
        url = place.url or post.url
        return done(store.change(post, program.clock(), "A person found it.", state="live", url=url))

    @app.put("/posts/{number}")
    def edit(number: int, new: Text) -> dict:
        post = find(number, new.seen, "draft")
        length, limit = program.network.length(new.text), program.network.limit
        if length > limit:
            raise HTTPException(422, f"The text has {length} characters, only {limit} are allowed.")
        try:
            return done(program.rewrite(post, new.text))
        except DoesNotFit:
            raise HTTPException(422, "The first line is too long for the first slide.") from None
        except Twin:
            raise HTTPException(409, "This text exists already.") from None

    @app.exception_handler(Changed)
    def changed(request: Request, error: Changed) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 409)

    app.mount("/files", StaticFiles(directory=store.folder / "files"))
    app.mount("/static", StaticFiles(directory=str(WEB)))
    return app
