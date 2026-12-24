"""How posts are usually sent: try, and try again if it fails."""

from publish_once.networks import Network
from publish_once.store import Post


def try_three_times(network: Network, post: Post) -> str:
    for _ in range(3):
        try:
            network.create(post)
            return "published"
        except Exception:  # noqa: S112 - this is what the usual loop does
            continue
    return "failed"


def try_once(network: Network, post: Post) -> str:
    try:
        network.create(post)
        return "published"
    except Exception:
        return "failed"
