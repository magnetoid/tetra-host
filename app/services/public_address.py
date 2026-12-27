"""Where a name that somebody typed leads, and whether the panel may connect there.

The panel runs beside databases and other services that trust whoever is on the same network. A
caller connects to the address it gets here, not to the name: the name may lead elsewhere the
next time it is looked up.
"""

from __future__ import annotations

import asyncio
import socket
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address

_NAT64 = IPv6Network("64:ff9b::/96")


class NotPublic(Exception):
    """The name leads to an address that isn't on the internet, or nowhere."""


class NoSuchName(NotPublic):
    """Nobody knows the name, or the name server didn't answer just now."""


def _really(address: IPv4Address | IPv6Address) -> IPv4Address | IPv6Address:
    """The IPv4 address that some IPv6 addresses only carry."""
    if isinstance(address, IPv6Address):
        if address in _NAT64:
            return IPv4Address(int(address) & 0xFFFFFFFF)
        return address.ipv4_mapped or address.sixtofour or address
    return address


async def public_addresses(host: str) -> list[str]:
    """The addresses of ``host``, IPv4 first. All of them must be public."""
    try:
        found = await asyncio.to_thread(socket.getaddrinfo, host, None, type=socket.SOCK_STREAM)
        addresses = [ip_address(entry[4][0]) for entry in found]
    except (OSError, ValueError) as exc:  # a UnicodeError for a name no DNS takes is a ValueError
        raise NoSuchName(host) from exc
    if not addresses or any(not real.is_global or real.is_multicast for real in map(_really, addresses)):
        raise NotPublic(host)
    return list(dict.fromkeys(str(one) for one in sorted(addresses, key=lambda address: address.version)))


async def public_address(host: str) -> str:
    """One address of ``host``, IPv4 if it has any."""
    return (await public_addresses(host))[0]
