"""What is new in the router's log. Each reader keeps for itself how far it read."""

import re
from datetime import timedelta

from app.services.docker_engine import DockerEngine
from app.times import utc_now

# Docker puts the time in front, always equally long, so later is greater.
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{9}Z", re.ASCII)
_AS_DOCKER = "%Y-%m-%dT%H:%M:%S.000000000Z"


async def new_lines(engine: DockerEngine, container: str, read_to: str) -> tuple[list[tuple[str, str]], str]:
    """Each line after ``read_to`` with its time, and how far that is. ``read_to`` is a time as Docker
    writes it, or "" for the whole log. One that can't be true is taken for now: nothing would ever be
    later."""
    latest = (utc_now() + timedelta(days=1)).strftime(_AS_DOCKER)
    if read_to and not (_TIME.fullmatch(read_to) and read_to < latest):
        read_to = utc_now().strftime(_AS_DOCKER)
    lines, last = [], read_to
    # Not splitlines(): it also splits at characters that a visitor can put into a header.
    for line in (await engine.container_log(container, since=read_to)).split("\n"):
        at, _, rest = line.partition(" ")
        if not _TIME.fullmatch(at) or not read_to < at < latest:
            continue
        last = max(last, at)
        lines.append((at, rest))
    return lines, last
