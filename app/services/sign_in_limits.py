"""How often somebody may be wrong about a password or a code.

Every way in that checks one goes through here. An attempt is counted before anything is checked,
and given back unless the password or code was wrong. Counting only afterwards would let through
as many as arrive at the same moment.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from ipaddress import IPv6Address, ip_address, ip_network

from fastapi import HTTPException, Request, status

from app.config import Settings
from app.rate_limit import InMemoryRateLimiter

ACCOUNT_FAILURES = 30
CODE_FAILURES = 10
WINDOW_SECONDS = 15 * 60


class WrongSecret(ValueError):
    """The password, code or invite that was given isn't right. The only thing that counts."""


class TooManyAttempts(HTTPException):
    def __init__(self, retry_after_seconds: int) -> None:
        minutes = -(-retry_after_seconds // 60)
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(retry_after_seconds)},
        )


def _network(address: str) -> str:
    """One customer of a provider gets a whole IPv6 /64, so that counts as one address."""
    try:
        ip = ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, IPv6Address):
        return str(ip.ipv4_mapped or ip_network((ip.packed, 64), strict=False))
    return str(ip)


class SignInLimits:
    def __init__(self, limiter: InMemoryRateLimiter, settings: Settings, address: str) -> None:
        self._limiter = limiter
        self._settings = settings
        # Where they come from, as it is counted and written into the audit log.
        self.address = _network(address)
        # Whether a wrong password or code was the last one allowed for now.
        self.used_up = False

    @classmethod
    def of(cls, request: Request) -> SignInLimits:
        address = request.client.host if request.client else "unknown"
        return cls(request.app.state.rate_limiter, request.state.settings, address)

    @asynccontextmanager
    async def attempt(self, account: str = "") -> AsyncIterator[None]:
        """Around the check of a password. ``account`` is the email as it was typed, whether an
        account has it or not, so that the answer is the same for both."""
        held = [(
            f"sign-in:address:{self.address}",
            self._settings.login_rate_limit_attempts,
            self._settings.login_rate_limit_window_seconds,
        )]
        if account:
            key = f"sign-in:account:{account.strip().lower()[:320]}"
            held.append((key, ACCOUNT_FAILURES, WINDOW_SECONDS))
        async with self._counted(held):
            yield

    @asynccontextmanager
    async def code(self, account: str) -> AsyncIterator[None]:
        """Around the check of a code, after the password was right."""
        async with self._counted([(f"sign-in:code:{account}", CODE_FAILURES, WINDOW_SECONDS)]):
            yield

    @asynccontextmanager
    async def _counted(self, limits: list[tuple[str, int, int]]) -> AsyncIterator[None]:
        counted: list[tuple[str, float]] = []
        last = False

        async def give_back() -> None:
            for key, counted_at in counted:
                await self._limiter.give_back(key, counted_at)

        for key, limit, window in limits:
            if limit <= 0:
                continue
            decision = await self._limiter.check(key, limit, window)
            if not decision.allowed:
                await give_back()
                raise TooManyAttempts(decision.retry_after_seconds)
            counted.append((key, decision.counted_at))
            last = last or decision.remaining == 0
        # Breaking off (CancelledError) isn't an Exception, so it stays counted.
        try:
            yield
        except WrongSecret:
            self.used_up = self.used_up or last
            raise
        except Exception:
            await give_back()
            raise
        else:
            await give_back()
