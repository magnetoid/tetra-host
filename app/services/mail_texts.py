"""What the panel's email says. Plain text, in English, with at most one link.

Each function gives ``(subject, text)``. A name that people chose goes through ``plain_name``
first, so that nobody can use the panel to send their own words or a web address to somebody.
"""

import re
from datetime import datetime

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


def _on(when: datetime) -> str:
    return f"{when.day} {when:%B %Y}, {when:%H:%M} UTC"


_NOT_YOU = "If this wasn't you, tell the people who run this panel right away."


def reset_link(link: str) -> Text:
    return (
        "A link for a new password",
        _signed(
            "Somebody asked for a new password for your account. Open this link to choose one:",
            link,
            "The link works once, for one hour. If you didn't ask for it, do nothing: your password stays as it is.",
        ),
    )


def password_changed(when: datetime, *, keys_ended: bool) -> Text:
    ended = (
        "Every sign-in from before has ended, and so have your API keys and the keys of your AI apps."
        if keys_ended
        else "Every other sign-in from before has ended."
    )
    return ("Your password was changed", _signed(f"The password of your account was changed on {_on(when)}.", ended, _NOT_YOU))


def address_changed(when: datetime, new: str) -> Text:
    return (
        "The email address of your account was changed",
        _signed(
            f"The email address of your account was changed to {new} on {_on(when)}.",
            "From now on you sign in with the new address, and messages from the panel go there.",
            _NOT_YOU,
        ),
    )


def second_step(when: datetime, on: bool) -> Text:
    if on:
        return (
            "A second step was added to your sign-in",
            _signed(
                f"From {_on(when)} your account asks for a code from your authenticator app at every sign-in.",
                "Keep your backup codes somewhere safe.",
                _NOT_YOU,
            ),
        )
    return (
        "The second step of your sign-in was switched off",
        _signed(
            f"From {_on(when)} your account asks only for your password at sign-in.",
            _NOT_YOU,
        ),
    )
