"""What a robot calls itself, from the list in ``open_data``."""

import json
import re
from functools import lru_cache
from pathlib import Path

OTHER = "Other"
NAMELESS = "Without a name"
_LOOKS_LIKE_ONE = re.compile(
    r"bot|crawl|spider|slurp|headless|lighthouse|preview|monitor|curl|wget|python|java/|go-http|axios|node",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _known() -> list[tuple[re.Pattern[str], str]]:
    rows = json.loads((Path(__file__).parent / "open_data" / "robots.json").read_text())
    return [(re.compile(pattern), name) for pattern, name in rows]


@lru_cache(maxsize=2048)
def robot_name(agent: str) -> str:
    """"" for a person's browser."""
    if not agent:
        return NAMELESS
    for pattern, name in _known():
        if pattern.search(agent):
            return name
    return OTHER if _LOOKS_LIKE_ONE.search(agent) else ""
