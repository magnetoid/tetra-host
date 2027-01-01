"""Which country an address is in, from the file in ``open_data``. Nothing is asked over the network."""

import mmap
from functools import lru_cache
from ipaddress import ip_address
from pathlib import Path

_FILE = Path(__file__).parent / "open_data" / "countries.bin"


class _Ranges:
    """Where each range starts, sorted, and after them all the country of each."""

    def __init__(self, data: mmap.mmap, at: int, width: int) -> None:
        self.data, self.width, self.starts = data, width, at + 4
        self.count = int.from_bytes(data[at : at + 4], "big")
        self.countries = self.starts + self.count * width
        self.end = self.countries + self.count * 2

    def find(self, wanted: int) -> str:
        low, high = 0, self.count
        while low < high:
            middle = (low + high) // 2
            at = self.starts + middle * self.width
            if int.from_bytes(self.data[at : at + self.width], "big") <= wanted:
                low = middle + 1
            else:
                high = middle
        at = self.countries + (low - 1) * 2
        return self.data[at : at + 2].decode("ascii").strip() if low else ""


@lru_cache(maxsize=1)
def _ranges() -> tuple[_Ranges, _Ranges]:
    with _FILE.open("rb") as file:
        data = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
    four = _Ranges(data, 0, 4)
    return four, _Ranges(data, four.end, 8)


def country_of(address: str) -> str:
    """Two letters, as in ISO 3166, or "" when it isn't known."""
    try:
        asked = ip_address(address)
    except ValueError:
        return ""
    if asked.version == 6 and asked.ipv4_mapped:
        asked = asked.ipv4_mapped
    if not asked.is_global:
        return ""
    four, six = _ranges()
    return four.find(int(asked)) if asked.version == 4 else six.find(int(asked) >> 64)
