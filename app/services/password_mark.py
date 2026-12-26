"""Which sign-ins a new password ends: all from before it."""

import hashlib
import hmac

from app.config import get_settings
from app.models import AdminUser


def password_mark(admin: AdminUser) -> str:
    """A sign-in carries this, and it changes with the password, so a new password ends every
    sign-in from before. It can be read by whoever holds the sign-in, and tells nothing."""
    key = f"password-mark:{get_settings().app_secret}"
    return hmac.new(key.encode(), admin.password_hash.encode(), hashlib.sha256).hexdigest()[:32]


def signed_in_since(admin: AdminUser, mark: str | None) -> bool:
    """Whether the password is still the one of that sign-in. Those from before December 2026
    carry no mark, and count until they run out."""
    return mark is None or hmac.compare_digest(mark, password_mark(admin))
