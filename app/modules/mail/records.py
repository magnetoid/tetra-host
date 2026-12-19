"""What a mail domain needs in DNS against what DNS has.

A record is "ok" when what is wanted is there, "different" when something else answers for
it (another SPF, another mail server) or a second TXT record of its kind is beside it (two
SPF records break both, RFC 7208 4.5), and "missing" when nothing does. Unrelated records at
the same name, such as a site verification TXT next to SPF, are left out of what is found.
"""

from typing import Any


def _clean(value: str) -> str:
    """One way of writing a value: quotes and split TXT strings joined, spaces evened, no
    trailing dot, lower case."""
    joined = value.strip().replace('" "', "").strip('"')
    return " ".join(joined.split()).rstrip(".").lower()


def _mx_host(value: str) -> str:
    """DNS answers "10 mail.example.com." for MX; the host is what counts."""
    return value.split()[-1] if value.split() else value


def _tag(wanted: str) -> str:
    """The kind of TXT record: "v=spf1", "v=dkim1", "v=dmarc1"."""
    return _clean(wanted).split(";")[0].split()[0] if wanted.strip() else ""


def compare(
    record_type: str, name: str, wanted: str, answers: list[str] | None
) -> dict[str, Any]:
    """``answers`` is what DNS has at the name for that type, or None when it couldn't be read."""
    check: dict[str, Any] = {
        "type": record_type, "name": name, "wanted": wanted, "found": [], "state": "missing",
        "unknown": answers is None,
    }
    if answers is None:
        return check
    if record_type == "MX":
        found = [_mx_host(a).rstrip(".") for a in answers]
    else:
        tag = _tag(wanted)
        found = [a.replace('" "', "").strip('"') for a in answers if _clean(a).startswith(tag)]
    check["found"] = found
    if found:
        want = _clean(wanted).replace(" ", "")
        same = any(_clean(a).replace(" ", "") == want for a in found)
        alone = record_type == "MX" or len(found) == 1
        check["state"] = "ok" if same and alone else "different"
    return check
