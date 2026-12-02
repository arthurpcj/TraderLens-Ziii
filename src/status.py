"""One-screen status: recent runs, sync position, token expiry, next scheduled run.

Entry: python -m src.status [--days N]      (Windows: double-click scripts\\status.bat)

Read-only: parses logs/ib_sync_*.log, reads data/state.json and .env (only the
expiry DATE, never the token) and asks Task Scheduler for last/next run. No Flex
call, no network. Output is ASCII-only so any console codepage prints it.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import state as state_mod
from . import token_expiry
from .constants import (
    ENV_PATH,
    EXPIRY_WARN_DAYS,
    GAP_THRESHOLD_DAYS,
    LOGS_DIR,
    STATE_PATH,
)
from .errors import StateCorruptError

TASK_NAME = "TraderLens IB Sync"
STALE_RUN_HOURS = 36   # no run at all for this long -> the task is probably not running

_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}),\d+ +(\w+) +(.*)$")
_RESULT = re.compile(r"^result: ([\w()]+) \(rc=(\d+)\) \| elapsed ([\d.]+)s")
_MODE = re.compile(r"\| mode=(\w+)")
_TAG = re.compile(r"^\[(OK|WARN|FAIL|STALE|TOKEN)\] (.*)$")


@dataclass
class Run:
    when: datetime
    mode: str = "?"
    label: str | None = None        # OK / RETRYABLE / HARD; None = no summary line
    rc: int | None = None
    elapsed: float | None = None
    notes: list[tuple[str, str]] = field(default_factory=list)   # (TAG, text)

    @property
    def complete(self) -> bool:
        return self.label is not None

    def headline(self) -> str:
        """The single most informative line of the run (fail > warn > fetched > ok)."""
        if not self.complete:
            return "no summary - interrupted, or still running (a dialog may be waiting)"
        for want in (("FAIL",), ("WARN", "STALE")):
            for tag, text in self.notes:
                if tag in want:
                    return f"{tag}: {text}"
        for tag, text in self.notes:
            if tag == "OK" and text.startswith(("fetched", "confirmation ingest")):
                return text
        for tag, text in self.notes:
            if tag == "OK":
                return text
        return "nothing to do"


def parse_runs(text: str) -> list[Run]:
    """Split log text into runs: start at '[..] logging to', end at 'result:'."""
    runs: list[Run] = []
    cur: Run | None = None
    for raw in text.splitlines():
        m = _LINE.match(raw)
        if not m:
            continue                       # traceback / continuation lines
        day, clock, _lvl, msg = m.groups()
        if msg.startswith("[..] logging to"):
            cur = Run(when=datetime.fromisoformat(f"{day} {clock}"))
            mm = _MODE.search(msg)
            if mm:
                cur.mode = mm.group(1)
            runs.append(cur)
            continue
        if cur is None or cur.complete:
            continue
        r = _RESULT.match(msg)
        if r:
            cur.label, cur.rc, cur.elapsed = r.group(1), int(r.group(2)), float(r.group(3))
            continue
        t = _TAG.match(msg)
        if t:
            cur.notes.append((t.group(1), t.group(2)))
    return runs


def load_recent_runs(logs_dir: Path, today: date, days: int) -> list[Run]:
    """Runs from the last `days` calendar days (local), oldest first."""
    since = today - timedelta(days=days - 1)
    runs: list[Run] = []
    for p in sorted(logs_dir.glob("ib_sync_*.log")):
        m = re.fullmatch(r"ib_sync_(\d{8})\.log", p.name)
        if not m:
            continue
        try:
            d = datetime.strptime(m.group(1), "%Y%m%d").date()
        except ValueError:
            continue
        if d < since:
            continue
        try:
            runs.extend(parse_runs(p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return runs


def task_info(name: str = TASK_NAME) -> dict | None:
    """Last/next run from Windows Task Scheduler. None = not Windows / not registered."""
    if sys.platform != "win32":
        return None
    ps = (
        f"$t = Get-ScheduledTask -TaskName '{name}' -ErrorAction Stop; "
        "$i = $t | Get-ScheduledTaskInfo; "
        "function F($d) { if ($d -and $d.Year -gt 2000) { $d.ToString('yyyy-MM-dd HH:mm') } else { '' } }; "
        "[pscustomobject]@{state=[string]$t.State; last=(F $i.LastRunTime); "
        "result=[int64]$i.LastTaskResult; next=(F $i.NextRunTime)} | ConvertTo-Json -Compress"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _short(s: str, width: int = 70) -> str:
    """Fit one line: drop a trailing ' (...)' aside first, else cut with '...'."""
    if len(s) <= width:
        return s
    cut = s.rfind(" (", 0, width + 1)
    if cut > 20:
        s = s[:cut]
    return s if len(s) <= width else s[: width - 3] + "..."


def _ago(d: date, today: date) -> str:
    n = (today - d).days
    return "today" if n == 0 else "1 day ago" if n == 1 else f"{n} days ago"


def assess(
    *, runs: list[Run], state: state_mod.State | None, expiry_left: int | None,
    task: dict | None, today_et: date, now: datetime,
) -> list[str]:
    """Reasons the user should look (empty list = healthy)."""
    why: list[str] = []
    if task and task.get("result") == 3:
        why.append("last scheduled run FAILED (exit code 3)")
    if state is not None:
        if state.last_error and str(state.last_error).startswith("AUTH"):
            why.append(f"IBKR auth error ({state.last_error}) - token expired or invalid?")
        g = state_mod.gap_days(state, today_et)
        if g is not None and g > GAP_THRESHOLD_DAYS:
            why.append(f"no successful sync for {g} days")
    if expiry_left is not None and expiry_left <= EXPIRY_WARN_DAYS:
        why.append("token expired" if expiry_left < 0 else f"token expires in {expiry_left} day(s)")
    if runs:
        idle = now - runs[-1].when
        if idle > timedelta(hours=STALE_RUN_HOURS):
            why.append(f"no run since {runs[-1].when:%Y-%m-%d %H:%M} (PC off, or the task is not running)")
    elif task is not None:
        why.append("no runs in the log yet")
    return why


def build_report(
    *, runs: list[Run], state: state_mod.State | None, expiry_raw: str | None,
    task: dict | None, today_et: date, now: datetime, days: int,
) -> str:
    L: list[str] = []
    w = L.append
    expiry_left: int | None = None
    try:
        exp = token_expiry.parse_expiry(expiry_raw)
        if exp is not None:
            expiry_left = (exp - now.date()).days
    except ValueError:
        exp = None

    w("=" * 64)
    w(f" TraderLens status        {now:%Y-%m-%d %H:%M} (local time)")
    w("=" * 64)
    why = assess(runs=runs, state=state, expiry_left=expiry_left, task=task,
                 today_et=today_et, now=now)
    if why:
        w(" >> NEEDS ATTENTION:")
        for x in why:
            w(f"    - {x}")
    else:
        w(" >> ALL GOOD")
    w("")

    w(" Position")
    if state is None:
        w("   state.json is unreadable (corrupt?) - the next run recovers it")
    else:
        ls = state.last_success_trade_date
        w(f"   Synced through (Activity)  : {ls} ({_ago(date.fromisoformat(ls), today_et)})" if ls
          else "   Synced through (Activity)  : never")
        lc = state.last_confirmation_date
        w(f"   Last same-day Confirmation : {lc}" if lc else "   Last same-day Confirmation : never")
        w(f"   Last error                 : {state.last_error or 'none'}"
          + (f"  (at {state.last_error_at[:16]} UTC)" if state.last_error and state.last_error_at else ""))
    if exp is None:
        w("   Token expires              : not configured (set IBKR_FLEX_TOKEN_EXPIRES in .env)")
    else:
        w(f"   Token expires              : {exp.isoformat()} "
          f"({'EXPIRED' if expiry_left < 0 else f'in {expiry_left} days'})")

    w("")
    w(" Scheduled task")
    if task is None:
        w("   not available (not registered, or not Windows)")
    else:
        res = task.get("result")
        res_txt = {0: "0 (OK)", 2: "2 (retryable)", 3: "3 (HARD - needs you)"}.get(res, str(res))
        w(f"   State : {task.get('state', '?')}")
        w(f"   Last  : {task.get('last') or 'never'}   result {res_txt}")
        w(f"   Next  : {task.get('next') or '-'}")

    w("")
    w(f" Runs, last {days} day(s)  (time = local)")
    if not runs:
        w("   no runs found in logs\\")
    else:
        cur_day = None
        for r in runs:
            if r.when.date() != cur_day:
                cur_day = r.when.date()
                n = sum(1 for x in runs if x.when.date() == cur_day)
                w(f"   {cur_day.isoformat()}  ({n} runs)")
            lab = (r.label or "????").ljust(9)
            el = f"{r.elapsed:5.1f}s" if r.elapsed is not None else "     -"
            w(f"     {r.when:%H:%M}  {r.mode:<12}{lab}{el}  {_short(r.headline())}")
    w("")
    w(" Details: logs\\ib_sync_YYYYMMDD.log   |   fix steps: docs/guides/OPERATIONS.md section 7")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.status", description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=3, help="how many days of runs to list (default 3)")
    ap.add_argument("--env", default=str(ENV_PATH))
    args = ap.parse_args(argv)
    try:                                   # never crash on a legacy console codepage
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

    # imported here: pulls in the whole pipeline, not needed by the pure parts
    from . import ib_sync

    now = datetime.now()
    try:
        state: state_mod.State | None = state_mod.load_state(STATE_PATH)
    except StateCorruptError:
        state = None
    runs = load_recent_runs(LOGS_DIR, now.date(), max(1, args.days))
    print(build_report(
        runs=runs, state=state,
        expiry_raw=ib_sync.get_token_expiry(Path(args.env)),
        task=task_info(), today_et=ib_sync.today_et(), now=now, days=max(1, args.days),
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
