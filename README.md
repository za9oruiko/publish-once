# publish-once

**Publishes posts on a schedule, and checks whether a post is up before it sends it again.**

A program sends a post, and the post is up, but the answer gets lost on the way back. Most programs simply try again, and followers see the post twice. publish-once writes down what it is about to do, looks whether the post is there, and only then decides.

**[Open the live demo](https://za9oruiko.github.io/publish-once/)** (choose what goes wrong, and watch)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/answer-lost-dark.png">
  <img src="docs/answer-lost-light.png" alt="The network takes a post, and its answer gets lost. On the left a program that tries three times: it sends the post again, followers see it twice, and the program says all went well. On the right publish-once: it notes that the outcome is unclear, asks the network what it has posted, finds the post, and followers see it once.">
</picture>

## Why I built it

My first version runs in n8n and has put about 300 posts on LinkedIn since July 2026. Once it skipped thirteen mornings in a row, because LinkedIn had switched off a version of its API, and it took two weeks to notice. It also reported "published" for posts that were not there. This version is written anew in Python, around such cases.

## What it does

1. **Writes.** A language model turns news with a source into a post with slides.
2. **Checks.** Code compares every figure in the post with the source. If one is made up, the text goes back.
3. **Asks.** Nothing goes out before a person has approved it.
4. **Publishes once.** After a lost answer it looks first, and sends again only if the post is not there.
5. **Speaks up.** If a planned post is not up after 15 minutes, somebody gets a message.

```mermaid
%%{init: {"flowchart": {"rankSpacing": 25}}}%%
flowchart TB
    P[Person approves] --> N[Write down: about to send] --> S[Send]
    S -->|clear answer| L[Post is up]
    S -->|no answer| K([Is it there?])
    K -->|yes| L
    K -->|no| N
    K -->|cannot look| Q[Ask a person]
```

[How it works in detail](docs/how-it-works.md)

## Does it hold?

10,000 posts on a simulated GoToSocial, where on average every second request goes wrong:

| | Posted twice | Not up | Reported wrongly | Asked a person |
| --- | ---: | ---: | ---: | ---: |
| The usual way, try three times | 2,051 | 768 | 1,540 | 0 |
| **publish-once** | **0** | **2** | **0** | **6** |

The two posts that are not up were given up after three hours of trouble, and somebody was told. On LinkedIn it costs more: only approved partners may look up posts by program, so there it asked a person 4,440 times. [All numbers](docs/how-it-works.md#measured)

## Run it

It needs no key and no account. The network is simulated, the answers of the model are recorded, and an hour passes in a minute.

```sh
docker compose up --build lab
```

Approve a post at <http://127.0.0.1:8000>. At <http://127.0.0.1:8001> you see what followers see, and choose what goes wrong next. To publish for real, copy `.env.example` to `.env`, enter your accounts, set the times in [`settings.toml`](settings.toml), and start `docker compose up --build app`.

## Tests

373 tests run on every push. They kill the program in the middle of sending, and play through every order of three troubles in a row. A real GoToSocial and a real Mastodon run there too. `python -m tests.sabotage` breaks the program in 84 places, and each time a test has to notice.

## Limits

- Made for one account and a few posts a day.
- The LinkedIn part has only met a simulated LinkedIn so far.
- On a server that does not recognise a repeated request, a second post is still possible: if the first request arrives more than five minutes late, or if the program freezes that long in the middle of it while a second one carries on.
- Code compares figures, not meaning. That is why a person reads every post.

## Built with

Python 3.12, SQLite, FastAPI, Playwright for the slides. [MIT](LICENSE). The font is [Archivo](publish_once/web/OFL.txt) (OFL). The texts in [`lab/samples.json`](lab/samples.json) come from [Eurostat](https://ec.europa.eu/eurostat/help/copyright-notice) and the [European Commission](https://digital-strategy.ec.europa.eu/en/pages/legal-notice) (CC BY 4.0) and are shortened. The posts were made from them by a language model, and neither is responsible for them.
