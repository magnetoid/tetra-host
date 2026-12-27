"""What the panel's email says. Plain text, in English, with at most one link.

Each function gives ``(subject, text)``. A name that people chose goes through ``plain_name``
first, so that nobody can use the panel to send their own words or a web address to somebody.
"""

import re
from datetime import datetime

from app.config import get_settings
from app.services.outbox import one_address

Text = tuple[str, str]

# A word that a mail app may turn into a link: a dot between letters or digits of any alphabet, "://" or "www.".
_LINK = re.compile(r"(?i)\w\.\w|://|^www\.")
LONGEST_READ = 200


def plain_name(name: str) -> str:
    """A team's or person's name as a message may show it: 60 characters, one line, no web address."""
    words = str(name or "")[:LONGEST_READ].split()
    return " ".join(word for word in words if not _LINK.search(word))[:60].strip()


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
        "Every sign-in from before has ended, and so have your API keys and the connections of your AI apps."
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


def _named(name: str, otherwise: str) -> str:
    return plain_name(name) or otherwise


_UNKNOWN = "If you don't know what this is about, do nothing."


def invitation(team: str, inviter: str, link: str, days: int) -> Text:
    team = _named(team, "a team")
    return (
        f"You are invited to {team}",
        _signed(
            f"{inviter if one_address(inviter or '') else 'Somebody'} invited you to {team} on {_panel()}. "
            "Open this link to choose a password and join:",
            link,
            f"The link works once, for {days} days. {_UNKNOWN}",
        ),
    )


def owner_invitation(account: str, link: str, days: int) -> Text:
    account = _named(account, "")
    return (
        f"Your account {account} is ready to set up" if account else "Your account is ready to set up",
        _signed(
            f"An account was made for you on {_panel()}"
            + (f": {account}." if account else ".")
            + " Open this link to choose a password and become its owner:",
            link,
            f"The link works once, for {days} days. {_UNKNOWN}",
        ),
    )


def account_waits(name: str, email: str, link: str) -> Text:
    # The address is whatever was typed at sign-up: only a plain one is repeated.
    who = f" ({email})" if one_address(email or "") else ""
    return (
        "A new account waits for approval",
        _signed(
            f"{_named(name, 'Somebody')}{who} signed up and waits for your approval. "
            "Approve or reject it in Platform admin:",
            link,
        ),
    )


def account_ready(name: str, link: str) -> Text:
    return (
        "Your account is ready",
        _signed(f"Your account {_named(name, '')} on {_panel()} was approved. Sign in here:".replace("  ", " "), link),
    )


def account_refused(name: str) -> Text:
    return (
        "Your account wasn't approved",
        _signed(
            f"The account {_named(name, '')} that you asked for on {_panel()} wasn't approved.".replace("  ", " "),
            "If you think this is a mistake, answer this message or write to the people who run the panel.",
        ),
    )
