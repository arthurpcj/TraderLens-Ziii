"""Flex token expiry reminder (no Flex call, no network).

A Flex token cannot be renewed programmatically: the user regenerates it in IBKR
Client Portal and updates `.env`. IBKR does not expose the expiry date via the
API, so the user records it in `.env` (`IBKR_FLEX_TOKEN_EXPIRES=YYYY-MM-DD`,
the end of the "Activation Period" shown in Flex Web Service Configuration).

This module only decides WHETHER and WHAT to say; showing it (once per day, one
merged message per run) is `notify.dispatch`.

Never raises into the caller: a reminder must not be able to break a fetch.
"""

from __future__ import annotations

import logging
from datetime import date

from .constants import EXPIRY_WARN_DAYS

log = logging.getLogger("tradelens.token_expiry")


def parse_expiry(raw: str | None) -> date | None:
    """Parse YYYY-MM-DD. None/blank -> None (feature off). Bad format -> ValueError."""
    if raw is None or not raw.strip():
        return None
    return date.fromisoformat(raw.strip())


def build_message(expires: date, today: date) -> str | None:
    """Notice text, or None when still more than EXPIRY_WARN_DAYS away."""
    left = (expires - today).days
    if left > EXPIRY_WARN_DAYS:
        return None
    if left > 1:
        when = f"in {left} days"
    elif left == 1:
        when = "tomorrow"
    elif left == 0:
        when = "TODAY"
    else:
        when = f"{-left} day(s) AGO - it has already expired"
    return (
        f"[TOKEN] IBKR Flex token expires {when} ({expires.isoformat()}). "
        "Regenerate it in IBKR Client Portal -> Settings -> Flex Web Service, "
        "then update IBKR_FLEX_TOKEN and IBKR_FLEX_TOKEN_EXPIRES in .env."
    )


def check(raw: str | None, today: date) -> str | None:
    """Return the notice message (and log it) if the token is within the warning
    window, else None. Missing config -> None; bad format -> one warning, None."""
    try:
        expires = parse_expiry(raw)
    except ValueError:
        log.warning("[TOKEN] IBKR_FLEX_TOKEN_EXPIRES=%r is not YYYY-MM-DD; reminder disabled", raw)
        return None
    if expires is None:
        return None
    message = build_message(expires, today)
    if message is not None:
        log.warning(message)
    return message
