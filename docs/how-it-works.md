# How it works

## One request is dangerous

Pictures can be uploaded twice, because nobody sees a file without a post. Questions can be asked as often as you like. Only the request that creates the post must never be repeated blindly. So the program first writes down that it is about to send, waits until this is safely on the disk, and then sends.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> draft
    draft --> approved: a person approves
    approved --> sending: written down first
    sending --> accepted: a clear yes
    sending --> approved: certainly not sent
    sending --> unsure: no clear answer,<br/>or killed
    unsure --> accepted: it is up
    unsure --> approved: it is not there
    unsure --> asking: the network<br/>does not say
    asking --> live: a person found it
    asking --> approved: a person did not
    accepted --> live: a stranger sees it
```

After a request with an unclear outcome, no way leads to a second one except through the question whether the post is up. The program tries again without looking only if certainly nothing was sent: there was no connection, or the network asked for a pause. A post that is refused, or three hours late, does not go out. A person can plan it again, and then the program looks first, where it may. [`store.py`](../publish_once/store.py) lists every way a post can go, and refuses any other.

Each step is one transaction with a version number, so of two programs that hold the same post only one can move it on. Every step stays in a log that the database refuses to change. The heart of it is [`publish.py`](../publish_once/publish.py), and it is short.

Nothing can be sent exactly once to somebody who cannot be asked. So it depends on the network how far a program gets on its own:

| | The same request twice | May a program look? | After a lost answer |
| --- | --- | --- | --- |
| Mastodon 5.0 | recognised by its key, for one hour | yes | looks, and repeats only what is not there |
| GoToSocial 0.22 | posted twice, although the key is the same | yes | looks, and repeats only what is not there |
| LinkedIn | no keys; seems to refuse a text it already has, but promises nothing | only approved partners | asks a person |

GoToSocial speaks the language of Mastodon. That it ignores the key came out when the tests ran against the real server.

## It speaks up

A program that only reports errors keeps quiet on the day it does nothing. So this one compares what should be there with what is there.

- Every slot has to end with a post. If one is refused, or is not up after fifteen minutes, somebody is told.
- So is a slot that has no approved post three hours ahead, a source that has brought nothing for two weeks, and a version of the LinkedIn API that will be switched off within two months.
- A post is called live only when somebody without an account has seen it, or a person has found it. Where the network does not allow this look, the program claims no more than "taken".

## The text is checked too

A model that writes well also invents well. Whether a figure is in the source is a question that needs no second model:

- Each figure in the text and on the slides has to stand in the source, with the same unit. "Half", "three million" and "one in three" count as figures too.
- No more than nine words in a row may be the same as in the source.
- No "today" and no "this year", because a post goes out days after its source was written.

What is wrong goes back to the model, twice at most, and then the idea is dropped. What code does not see is, for example, a wrong word next to a right figure. Claude Haiku once wrote "Solar now supplies most of the EU's renewable electricity, 44.2%". The figure is right and "most" is not. That is why a person reads every post, next to the sentences it comes from:

![The desk: a draft with four slides, its text, and beside it the sentences of the source with the figures marked. Below are buttons to approve it for the next free slot, to edit or to reject it.](desk.png)

An approval holds for exactly the text and the pictures that the person had on the screen. If one of them changes afterwards, the post does not go out.

## Measured

Each line stands for 10,000 posts on a pretended network, and on average every second request goes wrong in one of ten ways: the request or the answer gets lost, the request arrives up to four minutes late, the network answers with an error although the post is up, the program dies just before or just after sending, and so on.

| | | twice | not up | reported wrongly | asked a person |
|---|---|--:|--:|--:|--:|
| GoToSocial | Try once | 0 | 2,535 | 2,465 | 0 |
|  | Try three times | 2,051 | 768 | 1,540 | 0 |
|  | publish-once | 0 | 2 | 0 | 6 |
| Mastodon | Try once | 0 | 2,535 | 2,465 | 0 |
|  | Try three times | 0 | 768 | 1,540 | 0 |
|  | publish-once | 0 | 2 | 0 | 6 |
| LinkedIn | Try once | 0 | 2,535 | 2,465 | 0 |
|  | Try three times | 0 | 768 | 1,195 | 0 |
|  | publish-once | 0 | 0 | 0 | 4,440 |

- **Reported wrongly** means that the program says a post failed, and it is up. On that word a person would post it again.
- **After three hours of trouble publish-once gives up and says so**, because no post is better than one in the middle of the night. That is why two posts are not up. If it could not even look for so long, it asks a person.
- **On LinkedIn the price is a question.** Where a program may not look, asking is the only honest answer. The person in this run always looks properly. In real life far fewer requests go wrong.
- **Three tries never post twice on LinkedIn only because the pretended one refuses a text it already has.** The real one seems to do the same, but does not promise it.

`python -m lab.simulate` prints this table, and CI compares it with the one above. The tests go further:

- Every order of three troubles in a row, 1,331 of them, on each network: with one program, and with a second one that cuts in between the steps of the first. Each time readers see one post.
- The program is really killed, while it uploads, just before the post arrives, and just after it.
- A real GoToSocial and a real Mastodon run in CI, and somebody on the line swallows two answers. The usual loop leaves three posts on GoToSocial, publish-once one.
- The tests are tested, too: `python -m tests.sabotage` breaks the program in more than eighty places, one after the other, and each time a test has to notice.

## Limits

- It is made for one account and a few posts a day. What makes this hard is not the traffic but that nobody watches.
- The LinkedIn part has only met a pretended LinkedIn so far. It sends the same requests as the first version sends every day, with a newer version number.
- A LinkedIn token lives for 60 days. Then a person has to sign in again.
- On GoToSocial, a request that arrives more than five minutes late still becomes a second post, because it was not there when the program looked. So does one in the middle of which the program is frozen for that long while a second program goes on. When the first wakes up, it says so.
- A network that says no and posts all the same is believed, until somebody plans the post again.
- The program recognises its posts by their text. If a server rewrites texts, it cannot find them.
- The checks compare figures and the usual units, not meaning.
