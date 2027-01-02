"""What CrowdSec calls an attack, in plain words."""

import re

_KINDS = {
    "http-probing": "Looking for holes",
    "http-technology-probing": "Looking for holes",
    "http-cve-probing": "Trying known holes",
    "http-backdoors-attempts": "Looking for back doors",
    "http-sensitive-files": "Looking for secret files",
    "http-path-traversal-probing": "Reaching for the server's files",
    "http-admin-interface-probing": "Looking for admin pages",
    "http-sap-interface-probing": "Looking for admin pages",
    "http-wordpress-scan": "Looking for WordPress",
    "http-generic-bf": "Guessing passwords",
    "http-sqli-probing": "Breaking into the database",
    "http-xss-probing": "Planting scripts",
    "http-bad-user-agent": "Known attack tools",
    "http-w00tw00t": "Known attack tools",
    "http-open-proxy": "Using the server as a proxy",
    "http-crawl-non_statics": "Copying the whole site",
}
_KNOWN_HOLE = "Trying known holes"


def in_words(kind: str) -> str:
    name = kind.rpartition("/")[2]
    if words := _KINDS.get(name):
        return words
    if re.search(r"cve-?\d{4}|cve-\d", name, re.I):
        return _KNOWN_HOLE
    return re.sub(r"[-_ ]+", " ", name.removeprefix("http-")).strip().capitalize() or "Something else"
