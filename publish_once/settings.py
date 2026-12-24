"""What the owner decides stands in settings.toml. What has to stay secret comes from the environment."""

import os
import tomllib
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

from publish_once.networks import Network
from publish_once.networks.linkedin import LinkedIn
from publish_once.networks.mastodon import Mastodon
from publish_once.writer import Voice


@dataclass(frozen=True)
class Settings:
    zone: ZoneInfo
    times: tuple[time, ...]
    network: str
    drafts: int
    voice: Voice
    feeds: dict[str, str]

    @classmethod
    def read(cls, path: Path | str = "settings.toml") -> "Settings":
        told = tomllib.loads(Path(path).read_text())
        return cls(
            ZoneInfo(told["timezone"]),
            tuple(told["times"]),
            told["network"],
            told["drafts"],
            Voice(**told["voice"]),
            told["feeds"],
        )


def network(name: str) -> Network:
    if name == "linkedin":
        return LinkedIn(secret("LINKEDIN_TOKEN"), secret("LINKEDIN_AUTHOR"))
    return Mastodon(secret("MASTODON_URL"), secret("MASTODON_TOKEN"))


def secret(name: str) -> str:
    return os.environ.get(name) or exit_with(f"{name} is not set, see .env.example.")


def exit_with(why: str) -> str:
    raise SystemExit(why)
