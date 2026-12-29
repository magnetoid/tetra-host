"""How a service of a project is, in the words the console uses."""

from datetime import UTC, datetime
from typing import Any

_BUSY = {"restoring": "being restored", "starting": "starting", "deploying": "deploying now"}
_PART = {
    "failed": "stopped with an error", "crashing": "keeps crashing", "paused": "stands still since its backup",
    "unknown": "can't be checked now",
}
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _at(when: str) -> datetime:
    return datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(UTC)


def _day(at: datetime) -> str:
    return f"{at.day} {_MONTHS[at.month - 1]}"


def _day_and_time(at: datetime) -> str:
    return f"{_day(at)}, {at:%H:%M}"


def how_it_is(service: dict[str, Any]) -> str:
    """In a word or a few. What failed is in ``problem_lines``."""
    if busy := service.get("busy") or ("deploying" if service.get("deploying") else ""):
        return _BUSY.get(busy, busy)
    state = service["state"]
    if now := next((p for p in service.get("problems", []) if not p["deployment"]), None):
        if state == "stopped":
            return _small(now["what"])
    elif service.get("crashing"):  # a panel from before
        return "keeps crashing"
    app = service["kind"] == "app"
    # A preview counts as an app that ran from its first build on. A panel from before doesn't say
    # since when something is live.
    never_live = service.get("origin") == "git" and service.get("liveSince", True) is None
    if app and state != "running" and (never_live or not service.get("everRan", True)):
        return "not live yet"
    if state == "unknown":
        return "can't be checked now"
    return "live" if app and state == "running" else state


def problem_lines(service: dict[str, Any], *, all_of_them: bool = False) -> list[str]:
    """What is wrong with it, without what ``how_it_is`` says already."""
    said = "" if all_of_them else how_it_is(service)
    return [problem_line(p) for p in service.get("problems", []) if _small(p["what"]) != said]


def _small(what: str) -> str:
    return what[:1].lower() + what[1:]


def problem_line(problem: dict[str, Any]) -> str:
    if not problem["at"]:
        return problem["what"]
    at = _at(problem["at"])
    text = f"{problem['what']} {_day_and_time(at)}"
    if problem["still"]:
        still = _at(problem["still"])
        version = _day_and_time(still) if still.date() == at.date() else _day(still)
        text += f". The version from {version} still runs"
    return text


def part_word(state: str) -> str:
    return _PART.get(state, state)
