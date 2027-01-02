import asyncio
import sys

import pytest

from app.services.line_by_line import run_line_by_line


def _run(script: str, **given):
    heard: list[str] = []

    async def hear(line):
        heard.append(line)

    return asyncio.run(run_line_by_line([sys.executable, "-c", script], None, hear, **given)), heard


def test_it_reads_what_it_is_given_and_its_variables():
    script = "import os, sys; print(len(sys.stdin.read())); print(os.environ['P'], file=sys.stderr)"
    (code, said), heard = _run(script, stdin="x" * 300_000, env={"P": "1"})
    assert (code, sorted(heard)) == (0, ["1", "300000"]) and sorted(said.split("\n")) == sorted(heard)


@pytest.mark.parametrize("size", [10, 5_000_000])
def test_one_that_ends_before_it_has_read_all_still_says_why(size):
    (code, said), _ = _run("import sys; print('no such file'); sys.exit(3)", stdin="x" * size)
    assert (code, said) == (3, "no such file")
