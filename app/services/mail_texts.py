"""What the panel's email says. Plain text, in English, with at most one link.

Each function gives ``(subject, text)``. A name that people chose goes through ``plain_name``
first, so that nobody can use the panel to send their own words or a web address to somebody.
"""

import re

from app.config import get_settings

Text = tuple[str, str]

_ADDRESS = re.compile(r"(?i)\b(?:[a-z][a-z0-9+.-]*://|www\.)\S*|\S*\b[a-z0-9-]+\.[a-z]{2,}\b\S*")


def plain_name(name: str) -> str:
    """A team's or person's name as a message may show it: 60 characters, one line, no web address."""
    words = _ADDRESS.sub(" ", " ".join(str(name or "").split()))
    return " ".join(words.split())[:60].strip()


def _panel() -> str:
    return plain_name(get_settings().app_name) or "The panel"


def _signed(*paragraphs: str) -> str:
    return "\n\n".join((*paragraphs, _panel())) + "\n"


def test_message() -> Text:
    return (
        f"A test message from {_panel()}",
        _signed("This is a test message.", "If you can read it, the panel's email works."),
    )
