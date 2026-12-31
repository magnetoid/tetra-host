"""CI runs the suite on PostgreSQL in parts, side by side. No file may be in none of them."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def part(number: int, of: int) -> list[str]:
    script = ROOT / "scripts/ci/part-of-tests.sh"
    return subprocess.run(
        ["bash", script, str(number), str(of)], capture_output=True, text=True, check=True
    ).stdout.split()


def test_every_file_is_in_exactly_one_part():
    parts = [part(number, 4) for number in (1, 2, 3, 4)]
    assert sorted(sum(parts, [])) == sorted(f"tests/{file.name}" for file in (ROOT / "tests").glob("test_*.py"))
    assert max(map(len, parts)) - min(map(len, parts)) <= 1


@pytest.mark.parametrize("asked", [(0, 4), (5, 4)])
def test_a_part_that_doesnt_exist_is_an_error(asked):
    """No files would mean the whole suite to pytest."""
    with pytest.raises(subprocess.CalledProcessError):
        part(*asked)
