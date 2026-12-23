"""What `docker compose logs --timestamps` prints, taken apart into lines a person can filter."""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import accumulate
from typing import Literal

Level = Literal["error", "warning", "info"]
# How far back to look, as `--since` takes it.
Period = Literal["15m", "1h", "24h"]

DEFAULT_LINES = 500
MOST_LINES = 5000
# Docker itself splits what is longer than 16 KB.
LINE_LENGTH = 8000

_PREFIX = re.compile(r"([\w.-]+)\s+\| ?")
_TIME = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)) ?")
_COLOUR = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

_NAMES: dict[str, Level] = {
    **dict.fromkeys(("error", "err", "critical", "crit", "fatal", "panic", "alert", "emerg", "emergency"), "error"),
    **dict.fromkeys(("warn", "warning"), "warning"),
    **dict.fromkeys(("info", "notice", "log", "debug", "trace"), "info"),
}
_ANY_NAME = "|".join(sorted(_NAMES, key=len, reverse=True))
# What the line says of itself: `level=warn`, `[error]`, or a word in capitals near its start.
_SAID = re.compile(
    rf"\b(?:level|lvl|severity)=\"?({_ANY_NAME})\b|\[({_ANY_NAME})\]|^.{{0,60}}?\b((?-i:{_ANY_NAME.upper()}))\b",
    re.IGNORECASE,
)
_SOUNDS_BAD = re.compile(
    r"\b(?:\w*error|\w*exception|fatal|panic|traceback|critical|failed)\b(?!=)", re.IGNORECASE
)
_SOUNDS_ODD = re.compile(r"\b(?:\w*warning|warn|deprecated)\b", re.IGNORECASE)


@dataclass(frozen=True)
class LogLine:
    # None for a line that Docker added itself.
    time: datetime | None
    container: str
    level: Level
    text: str
    # Part of the error or warning above it, such as a line of a stack trace.
    follows: bool = False


def _json_level(text: str) -> Level | None:
    if not text.startswith("{"):
        return None
    try:
        entry = json.loads(text)
    except (ValueError, RecursionError):
        return None
    said = next((entry[k] for k in ("level", "severity", "lvl") if k in entry), None)
    if isinstance(said, int | float):  # pino and bunyan count: 30 info, 40 warning, 50 error
        return "error" if said >= 50 else "warning" if said >= 40 else "info"
    return _NAMES.get(str(said).lower())


def level_of(text: str) -> Level:
    """What the line says of itself, or else what its words sound like."""
    if known := _json_level(text):
        return known
    if said := _SAID.search(text):
        return _NAMES[next(name for name in said.groups() if name).lower()]
    if _SOUNDS_BAD.search(text):
        return "error"
    return "warning" if _SOUNDS_ODD.search(text) else "info"


def _split(output: str) -> Iterable[tuple[datetime | None, str, str]]:
    # Not splitlines(): it also splits at characters that belong to the text.
    for raw in output.split("\n"):
        line = _COLOUR.sub("", raw).replace("\x00", "").rstrip("\r")
        if not line:
            continue
        container, time = "", None
        if prefix := _PREFIX.match(line):
            container, line = prefix[1], line[prefix.end():]
        if stamp := _TIME.match(line):
            time, line = datetime.fromisoformat(stamp[1]), line[stamp.end():]
        if len(line) > LINE_LENGTH:
            line = f"{line[:LINE_LENGTH]}… ({len(line) - LINE_LENGTH} more characters)"
        yield time, container, line


def read(output: str) -> list[LogLine]:
    """Oldest first. Compose prints one container after the other, so they are sorted by time."""
    found: list[LogLine] = []
    above: dict[str, LogLine] = {}
    for time, container, text in _split(output):
        last = above.get(container)
        if last and last.level != "info" and text[:1].isspace():
            line = LogLine(time, container, last.level, text, follows=True)
        else:
            line = LogLine(time, container, level_of(text), text)
        above[container] = line
        found.append(line)
    if len({line.container for line in found if line.time}) < 2:
        return found
    # A line without a time stays behind the one above it.
    times = accumulate((line.time for line in found), lambda before, now: now or before)
    first = next(line.time for line in found if line.time)
    return [line for _, line in sorted(zip(times, found, strict=True), key=lambda pair: pair[0] or first)]
