#!/usr/bin/env python3
"""Make the two files that Analytics looks countries and robots up in.

    python scripts/make-analytics-data.py dbip-country-lite-YYYY-MM.csv.gz crawler-user-agents.json

Where both come from is in app/modules/analytics/open_data/NOTICE.md.
"""

import csv
import gzip
import json
import re
import sys
from array import array
from ipaddress import ip_address
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "app/modules/analytics/open_data"


def part(ranges: list[tuple[int, str]], kind: str) -> bytes:
    """How many, where each starts, and the country of each. Neighbours of one country are one."""
    starts, countries, last = array(kind), bytearray(), None
    for start, country in ranges:
        if country != last:
            starts.append(start)
            countries += country.encode()
            last = country
    if sys.byteorder == "little":
        starts.byteswap()
    return len(starts).to_bytes(4, "big") + starts.tobytes() + bytes(countries)


def make_countries(source: str) -> None:
    four, six = [], []
    with gzip.open(source, "rt") as file:
        for first, _, country in csv.reader(file):
            address = ip_address(first)
            country = "  " if country == "ZZ" else country
            if address.version == 4:
                four.append((int(address), country))
            # The second half of an address is one network's own.
            elif not six or six[-1][0] != int(address) >> 64:
                six.append((int(address) >> 64, country))
    (DATA / "countries.bin").write_bytes(part(sorted(four), "I") + part(sorted(six), "Q"))


def always_in(pattern: str) -> str:
    """The longest text that whatever matches has in it. Looking for that is many times faster than the pattern."""
    runs, run = [""], ""
    for kind, value in re._parser.parse(pattern):
        if str(kind) == "LITERAL":
            run += chr(value)
        else:
            runs, run = [*runs, run], ""
    return max([*runs, run], key=len)


def make_robots(source: str) -> None:
    def name(robot: dict) -> str:
        found = [m[0] for agent in robot["instances"] if (m := re.search(robot["pattern"], agent))]
        # As most of them write it: "ClaudeBot" and not "claudebot".
        said = max(found, key=lambda s: sum(c.isupper() for c in s), default=re.sub(r"\\(.)", r"\1", robot["pattern"]))
        said = re.sub(r"^https?://([^/]+).*", r"\1", said)
        return re.split(r"[;(]|/(?!/)(?<!//)[0-9]", said.strip(" /;():^"))[0].strip(" /)")[:40]

    robots = json.loads(Path(source).read_text())
    # AI robots first, then the more exact name before the shorter one that is in it.
    robots.sort(key=lambda r: (not any(t.startswith("ai-") for t in r.get("tags", [])), -len(r["pattern"])))
    rows = ",\n".join(json.dumps([r["pattern"], name(r), always_in(r["pattern"])]) for r in robots)
    (DATA / "robots.json").write_text(f"[\n{rows}\n]\n")


if __name__ == "__main__":
    make_countries(sys.argv[1])
    make_robots(sys.argv[2])
