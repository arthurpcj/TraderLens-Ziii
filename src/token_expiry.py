"""Flex token expiry reminder (no Flex call, no network).

A Flex token cannot be renewed programmatically: the user regenerates it in IBKR
Client Portal and updates `.env`. IBKR does not expose the expiry date via the
API, so the user records it in `.env` (`IBKR_FLEX_TOKEN_EXPIRES=YYYY-MM-DD`).
Within EXPIRY_WARN_DAYS of that date every run logs a notice; the first
interactive run of the day additionally holds the console open until a key is
pressed, so a scheduled-task window cannot scroll past unnoticed.

Never raises into the caller: a reminder must not be able to break a fetch.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from . import state as state_mod
from .constants import EXPIRY_WARN_DAYS
from .errors import StateCorruptError

log = logging.getLogger("tradelens.token_expiry")


@dataclass(frozen=True)
class Reminder:
    """A due expiry notice. `prompt_due` = first notice of the local day."""
    message: str
    prompt_due: bool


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


def check(raw: str | None, today: date, state_path: str | Path) -> Reminder | None:
    """Log a notice if the token is within the warning window.

    Returns a Reminder (for `acknowledge`) or None. Safe on any input: missing
    config -> None; bad format -> one warning, None; corrupt state -> treated
    as 'not yet prompted today' (the pipeline handles corruption itself).
    """
    try:
        expires = parse_expiry(raw)
    except ValueError:
        log.warning("[TOKEN] IBKR_FLEX_TOKEN_EXPIRES=%r is not YYYY-MM-DD; reminder disabled", raw)
        return None
    if expires is None:
        return None
    message = build_message(expires, today)
    if message is None:
        return None
    log.warning(message)
    try:
        already = state_mod.load_state(state_path).last_expiry_warn_date == today.isoformat()
    except StateCorruptError:
        already = False
    return Reminder(message=message, prompt_due=not already)


def _interactive() -> bool:
    try:
        return bool(sys.stdin) and sys.stdin.isatty()
    except (ValueError, OSError):
        return False


def _wait_for_enter() -> None:
    try:
        input("\n>>> Token expiry reminder — press Enter to close this window... ")
    except EOFError:
        pass


def acknowledge(
    reminder: Reminder | None,
    today: date,
    state_path: str | Path,
    *,
    interactive: Callable[[], bool] = _interactive,
    wait: Callable[[], None] = _wait_for_enter,
) -> bool:
    """Hold the console until a key press — at most once per local day.

    Only when a reminder is due, this is the day's first one, and a human is on
    the console (stdin is a TTY). The day is marked only when we actually
    prompted, so a background run never consumes the day's prompt.
    Returns True if it prompted.
    """
    if reminder is None or not reminder.prompt_due or not interactive():
        return False
    try:
        state = state_mod.load_state(state_path)
        state.last_expiry_warn_date = today.isoformat()
        state_mod.save_state(state, state_path)
    except (StateCorruptError, OSError) as exc:
        log.warning("[TOKEN] could not record reminder date (%s); may prompt again", exc)
    print(f"\n{reminder.message}", file=sys.stderr)
    wait()
    return True
