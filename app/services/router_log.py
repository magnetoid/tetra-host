"""What is new in the router's log. Each reader keeps for itself how far it read."""

from app.services.docker_engine import DockerEngine


async def new_lines(engine: DockerEngine, container: str, read_to: str) -> tuple[list[tuple[str, str]], str]:
    """Each line after ``read_to`` with its time, and how far that is. ``read_to`` is a time as Docker
    writes it, or "" for the whole log."""
    lines, last = [], read_to
    for line in (await engine.container_log(container, since=read_to)).splitlines():
        # Docker puts the time in front, always equally long, so later is greater.
        at, _, rest = line.partition(" ")
        if at <= read_to or not at.endswith("Z"):
            continue
        last = max(last, at)
        lines.append((at, rest))
    return lines, last
