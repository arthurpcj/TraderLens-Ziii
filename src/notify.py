"""User-attention notices for the unattended scheduled run.

The scheduled task runs windowless (pythonw). Normal runs show nothing; only
three situations need the user, and each is shown at most once per local day,
merged into ONE message per run:

  - KIND_HARD   run ended in a HARD failure (exit 3 / config error / crash)
  - KIND_EXPIRY Flex token is within the warning window (see token_expiry)
  - KIND_STALE  no successful sync for too long (possible data gap)

Where it is shown depends on who is looking:
  - stdin is a terminal (manual run, wrapper.bat): console message + Enter. The
    HARD kind is skipped here: the terminal already shows the error and
    run_ib_sync.bat holds the window open on exit 3.
  - no terminal (scheduled task): a native Windows MessageBox (stdlib ctypes).
  - non-Windows / dialog unavailable: log only. The day is NOT consumed.

Never raises: a notification must not be able to break a fetch.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from . import state as state_mod
from .errors import StateCorruptError

log = logging.getLogger("tradelens.notify")

KIND_HARD = "hard"
KIND_EXPIRY = "expiry"
KIND_STALE = "stale"

# kind -> State field holding the local date it was last shown
_STATE_FIELD = {
    KIND_HARD: "last_hard_alert_date",
    KIND_EXPIRY: "last_expiry_warn_date",
    KIND_STALE: "last_stale_alert_date",
}

TITLE = "TraderLens - action needed"

# MessageBox flags: MB_OK | MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST
_MB_FLAGS = 0x0 | 0x30 | 0x10000 | 0x40000


@dataclass(frozen=True)
class Notice:
    kind: str
    message: str


def _messagebox(title: str, message: str) -> bool:
    """Blocking native dialog. True once the user dismissed it."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        if ctypes.windll.user32.MessageBoxW(None, message, title, _MB_FLAGS) == 0:
            log.warning("[NOTIFY] MessageBox failed (no interactive desktop?); notice stays in the log")
            return False
        return True
    except Exception as exc:  # no desktop / ctypes failure
        log.warning("[NOTIFY] dialog unavailable (%s); notice stays in the log", exc)
        return False


def _interactive() -> bool:
    try:
        return bool(sys.stdin) and sys.stdin.isatty()
    except (ValueError, OSError):
        return False


def _console(message: str) -> bool:
    """Print + wait for Enter. True once acknowledged."""
    try:
        if sys.stderr is not None:
            print(f"\n{message}", file=sys.stderr)
        input("\n>>> press Enter to close this window... ")
    except EOFError:
        pass
    return True


def dispatch(
    notices: list[Notice],
    today: date,
    state_path: str | Path,
    *,
    interactive: Callable[[], bool] = _interactive,
    console: Callable[[str], bool] = _console,
    dialog: Callable[[str, str], bool] = _messagebox,
) -> bool:
    """Show the notices not yet shown today, merged into one message.

    Records the day per kind only when something was actually shown. Returns
    True if a message was shown.
    """
    try:
        return _dispatch(notices, today, state_path, interactive, console, dialog)
    except Exception as exc:  # last-resort guard: never break the run
        log.warning("[NOTIFY] failed (%s); notices stay in the log", exc)
        return False


def _dispatch(notices, today, state_path, interactive, console, dialog) -> bool:
    try:
        state = state_mod.load_state(state_path)
    except StateCorruptError:
        state = state_mod.State()   # treat as nothing shown yet
    day = today.isoformat()
    tty = interactive()
    due = [
        n for n in notices
        if getattr(state, _STATE_FIELD[n.kind]) != day
        and not (tty and n.kind == KIND_HARD)
    ]
    if not due:
        return False
    text = "\n\n".join(n.message for n in due)
    shown = console(text) if tty else dialog(TITLE, text)
    if not shown:
        return False
    try:
        fresh = state_mod.load_state(state_path)
    except StateCorruptError:
        fresh = state_mod.State()
    for n in due:
        setattr(fresh, _STATE_FIELD[n.kind], day)
    try:
        state_mod.save_state(fresh, state_path)
    except OSError as exc:
        log.warning("[NOTIFY] could not record shown date (%s); may show again", exc)
    return True
