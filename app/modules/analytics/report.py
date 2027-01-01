"""Everything that Analytics shows about some apps together, or about one."""

import csv
import io
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.counting import DAY
from app.modules.analytics.service import (
    DIRECT,
    PERIOD_DAYS,
    STEP_NAMES,
    AnalyticsService,
    Numbers,
    Only,
    Span,
    largest,
)
from app.modules.analytics.summing import KEEP_DAYS
from app.services.csv_cells import plain_cell
from app.services.refusals import Refused

PARTS = {
    "pages": "page", "sources": "source", "countries": "country", "devices": "device", "robots": "robot",
    "failed_addresses": "failed",
}
_SHOWN = 50
# More single page views than these take longer to read than anybody waits.
NARROWED_AT_MOST = 200_000
COMPARED = ("visitors", "pageviews", "visits", "requests", "failed")


class TooMany(Refused):
    """Nothing is wrong with what was asked; there is only too much of it."""


@dataclass(frozen=True)
class Report:
    span: Span
    only: Only
    counted: bool
    online: int
    now: Numbers
    # As long a time right before. None when not all of it is kept.
    before: Numbers | None
    # In percent, by name. Not there when it was 0 before.
    change: dict[str, int]
    parts: dict[str, list[tuple[str, int]]]

    @property
    def typical(self) -> str | None:
        """The step that the middle one of all answers is in. None when no answer says how long it took."""
        steps = self.now.steps
        middle, so_far = sum(steps.values()) / 2, 0
        if not middle:
            return None
        for name in STEP_NAMES:
            so_far += steps[name]
            if so_far >= middle:
                return name.removeprefix("ms_")
        return None

    def as_csv(self) -> str:
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["part", "name", "count"])
        for name in ("visitors", "pageviews", "visits", *(() if self.only else ("requests", "robots", "failed"))):
            writer.writerow(["total", name, getattr(self.now, name)])
        for name, visits in zip(self.span.names(), self.now.visits_by, strict=True):
            writer.writerow(["visits", name, visits])
        for part, rows in self.parts.items():
            writer.writerows([part, plain_cell(name or "unknown"), count] for name, count in rows)
        return out.getvalue()


async def report(session: AsyncSession, sites: list[str], span: Span, only: Only = Only()) -> Report:
    if only and PERIOD_DAYS[span.period] > KEEP_DAYS:
        raise Refused("Choose at most 90 days to narrow it down.", 422)
    service = AnalyticsService(session)
    if only and await service.views_since(sites, span.start) > NARROWED_AT_MOST:
        raise TooMany("There are too many page views in this time to narrow it down. Choose a shorter one.", 422)
    now = _together(await service.numbers(sites, span, only), span)
    before, earlier = None, span.before()
    since = await service.known_since(sites)
    views_since = (span.end // DAY - 1 - KEEP_DAYS) * DAY
    if since is not None and since <= earlier.start and (not only or earlier.start >= views_since):
        before = _together(await service.numbers(sites, earlier, only), earlier)
    named = await service.parts(sites, span, only)
    parts = {part: largest(named[kind], _SHOWN) for part, kind in PARTS.items()}
    parts["sources"] = [(name or DIRECT, count) for name, count in parts["sources"]]
    return Report(
        span, only, since is not None, await service.online(sites), now, before,
        _change(now, before) if before else {}, parts,
    )


def _together(each: dict[str, Numbers], span: Span) -> Numbers:
    found = Numbers.none(span)
    for numbers in each.values():
        found.add(numbers)
    return found


def _change(now: Numbers, before: Numbers) -> dict[str, int]:
    """Without the running hour or day, which would look like a fall until it is over."""
    found = {}
    for name in COMPARED:
        then = sum(getattr(before, f"{name}_by")[:-1])
        if then:
            found[name] = round((sum(getattr(now, f"{name}_by")[:-1]) - then) / then * 100)
    return found
