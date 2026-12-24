"""Posts that a language model wrote once, kept so that the lab and the tests need no key.

python -m lab.samples lets a model write them again. It needs a key and costs about a cent.
"""

import json
from pathlib import Path

from publish_once import writer
from publish_once.model import Model, Usage
from publish_once.networks.mastodon import Mastodon
from publish_once.store import Idea

FILE = Path(__file__).parent / "samples.json"


class Recorded:
    """Gives the same answers again, the wrong ones too."""

    def __init__(self):
        kept = json.loads(FILE.read_text())
        self.name, self.samples = kept["model"], kept["samples"]

    def ask(self, messages: list[dict], schema: dict, usage: Usage) -> dict:
        sample = next(sample for sample in self.samples if sample["text"] in messages[1]["content"])
        return sample["answers"][len(messages) // 2 - 1]


class Recorder:
    def __init__(self, model: Model):
        self.model, self.name, self.answers = model, model.name, []

    def ask(self, messages: list[dict], schema: dict, usage: Usage) -> dict:
        self.answers.append(self.model.ask(messages, schema, usage))
        return self.answers[-1]


def main() -> None:
    kept, dollars = json.loads(FILE.read_text()), 0.0
    for sample in kept["samples"]:
        recorder = Recorder(Model.from_env())
        idea = Idea(0, sample["url"], sample["title"], sample["text"], sample["source"])
        try:
            draft = writer.write(recorder, idea, writer.Voice(), Mastodon("https://social.example", ""))
            dollars += draft.usage.dollars
            print(f"{draft.tries} {draft.text}\n")
        except writer.NotGoodEnough as why:
            print(f"refused: {why}\n")
        kept["model"], sample["answers"] = recorder.name, recorder.answers
    FILE.write_text(json.dumps(kept, ensure_ascii=False, indent=1) + "\n")
    print(f"${dollars:.4f}")


if __name__ == "__main__":
    main()
