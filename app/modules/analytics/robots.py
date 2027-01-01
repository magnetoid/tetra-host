"""What a robot calls itself, from the list in ``open_data``."""

import json
import re
from functools import lru_cache
from pathlib import Path

OTHER = "Other"
NAMELESS = "Without a name"
_READ = 500
_LOOKS_LIKE_ONE = re.compile(
    r"bot|crawl|spider|slurp|headless|lighthouse|preview|monitor|curl|wget|python|java/|go-http|axios|node",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _known() -> list[tuple[str, re.Pattern[str], str]]:
    rows = json.loads((Path(__file__).parent / "open_data" / "robots.json").read_text())
    return [(always_in, re.compile(pattern), name) for pattern, name, always_in in rows]


@lru_cache(maxsize=2048)
def robot_name(agent: str) -> str:
    """"" for a person's browser. Anybody can send new and long ones, and the panel waits for this: only
    the beginning is read, and a pattern is tried only where the text it always has is there."""
    agent = agent[:_READ]
    if not agent:
        return NAMELESS
    for always_in, pattern, name in _known():
        if always_in in agent and pattern.search(agent):
            return name
    return OTHER if _LOOKS_LIKE_ONE.search(agent) else ""
