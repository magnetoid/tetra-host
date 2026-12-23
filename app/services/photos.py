"""A person's photo: a small picture kept with their account, as a ``data:`` address."""

import base64
import binascii
import re

# The console makes it 160 by 160 before sending, which is a few KB.
LARGEST = 40_000

_ADDRESS = re.compile(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]+={0,2})")


def _is(kind: str, data: bytes) -> bool:
    if kind == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if kind == "jpeg":
        return data.startswith(b"\xff\xd8\xff")
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def checked_photo(photo: str) -> str:
    """The photo as it is kept, or ValueError with what to say. Empty means none.

    It is shown to other people, so only a picture itself is taken: never an address to load from
    elsewhere, and no SVG, which can hold scripts."""
    if not photo:
        return ""
    if len(photo) > LARGEST:
        raise ValueError("That picture is too large. Use one of at most 29 KB.")
    found = _ADDRESS.fullmatch(photo)
    try:
        if found and _is(found[1], base64.b64decode(found[2], validate=True)):
            return photo
    except binascii.Error:
        pass
    raise ValueError("Use a PNG, JPEG or WebP picture.")
