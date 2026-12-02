"""status: log parsing, health assessment, report. Pure + injected; no Flex/network."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from src import state as st, status as sx

NOW = datetime(2026, 12, 2, 10, 30)
TODAY = NOW.date()

LOG = """\
2026-12-02 04:00:31,000 INFO    [..] network ready
2026-12-02 04:00:31,100 INFO    [..] logging to D:\\x\\ib_sync_20261202.log | mode=auto | trade-date(ET)=2026-12-01
2026-12-02 04:00:31,200 INFO    [OK] auto: nothing due at this NY hour (Confirmation in / pre-slot), skip
2026-12-02 04:00:31,300 INFO    result: OK (rc=0) | elapsed 0.0s
2026-12-02 05:00:31,100 INFO    [..] logging to D:\\x\\ib_sync_20261202.log | mode=auto | trade-date(ET)=2026-12-01
2026-12-02 05:00:32,000 INFO    [OK] fetched 186 trades: 0 new, 186 healed (order_id/fifo/etc backfill), 0 dupes
2026-12-02 05:00:32,100 INFO    [OK] 2026-11-30: 4 rows -> mts_trades_2026-11-30.csv
2026-12-02 05:00:32,200 INFO    result: OK (rc=0) | elapsed 1.1s
2026-12-02 08:00:31,100 INFO    [..] logging to D:\\x\\ib_sync_20261202.log | mode=auto | trade-date(ET)=2026-12-01
2026-12-02 08:00:31,200 ERROR   [FAIL] Flex auth error (Token has expired.) -> renew token
2026-12-02 08:00:31,300 WARNING [STALE] last successful Activity pull: 2026-11-30 (2 days ago)
Traceback (most recent call last):
  File "x.py", line 1
2026-12-02 08:00:31,400 INFO    result: HARD (rc=3) | elapsed 0.3s
2026-12-02 09:00:31,100 INFO    [..] logging to D:\\x\\ib_sync_20261202.log | mode=confirmation | trade-date(ET)=2026-12-01
"""


def _runs():
    return sx.parse_runs(LOG)


# --- parsing ---

def test_parse_splits_runs_and_extracts_fields():
    r = _runs()
    assert [(x.when.strftime("%H:%M"), x.mode, x.label, x.rc) for x in r] == [
        ("04:00", "auto", "OK", 0),
        ("05:00", "auto", "OK", 0),
        ("08:00", "auto", "HARD", 3),
        ("09:00", "confirmation", None, None),
    ]
    assert r[1].elapsed == 1.1


def test_headline_priority_fail_over_stale_over_fetch_over_ok():
    r = _runs()
    assert r[0].headline().startswith("auto: nothing due")
    assert r[1].headline().startswith("fetched 186 trades")        # not the csv line
    assert r[2].headline().startswith("FAIL: Flex auth error")      # FAIL beats STALE
    assert "interrupted" in r[3].headline()                         # no summary line


def test_run_without_any_note_says_nothing_to_do():
    run = sx.parse_runs(
        "2026-12-02 04:00:00,000 INFO    [..] logging to x | mode=auto | t\n"
        "2026-12-02 04:00:00,100 INFO    result: OK (rc=0) | elapsed 0.0s\n")[0]
    assert run.headline() == "nothing to do"


def test_lines_before_first_run_and_garbage_are_ignored():
    assert sx.parse_runs("random\n2026-12-02 04:00:00,000 INFO    [OK] orphan\n") == []


def test_load_recent_runs_filters_by_day_window(tmp_path):
    for d in ("20261130", "20261201", "20261202"):
        (tmp_path / f"ib_sync_{d}.log").write_text(
            f"{d[:4]}-{d[4:6]}-{d[6:]} 04:00:00,000 INFO    [..] logging to x | mode=auto | t\n"
            f"{d[:4]}-{d[4:6]}-{d[6:]} 04:00:00,100 INFO    result: OK (rc=0) | elapsed 0.0s\n",
            encoding="utf-8")
    (tmp_path / "ib_sync_garbage.log").write_text("x", encoding="utf-8")
    assert len(sx.load_recent_runs(tmp_path, TODAY, 1)) == 1
    assert len(sx.load_recent_runs(tmp_path, TODAY, 2)) == 2
    assert len(sx.load_recent_runs(tmp_path, TODAY, 30)) == 3


def test_load_recent_runs_missing_dir_is_empty(tmp_path):
    assert sx.load_recent_runs(tmp_path / "nope", TODAY, 3) == []


# --- assessment ---

def _ok_state(**kw):
    base = dict(last_success_trade_date="2026-12-01", last_confirmation_date="2026-12-01")
    base.update(kw)
    return st.State(**base)


def _assess(**over):
    args = dict(runs=_runs()[:2], state=_ok_state(), expiry_left=100,
                task={"result": 0}, today_et=date(2026, 12, 2), now=NOW)
    args.update(over)
    return sx.assess(**args)


def test_assess_healthy():
    assert _assess() == []


def test_assess_flags_each_problem():
    assert any("exit code 3" in x for x in _assess(task={"result": 3}))
    assert any("auth error" in x for x in _assess(state=_ok_state(last_error="AUTH:1012")))
    assert any("no successful sync for 9 days" in x
               for x in _assess(state=_ok_state(last_success_trade_date="2026-11-23")))
    assert any("expires in 14" in x for x in _assess(expiry_left=14))
    assert _assess(expiry_left=15) == []
    assert any("expired" in x for x in _assess(expiry_left=-1))


def test_assess_retryable_alone_is_not_an_alarm():
    assert _assess(task={"result": 2}) == []


def test_assess_no_recent_run():
    old = _runs()[:1]
    old[0].when = NOW - timedelta(hours=sx.STALE_RUN_HOURS + 1)
    assert any("no run since" in x for x in _assess(runs=old))


def test_assess_never_succeeded_is_not_a_gap():
    assert _assess(state=st.State()) == []


# --- report ---

def _report(**over):
    args = dict(runs=_runs(), state=_ok_state(), expiry_raw="2027-04-20",
                task={"state": "Ready", "last": "2026-12-02 08:00", "result": 3, "next": "2026-12-03 04:00"},
                today_et=date(2026, 12, 2), now=NOW, days=3)
    args.update(over)
    return sx.build_report(**args)


def test_report_shows_all_sections_and_is_ascii():
    out = _report()
    for needle in ("NEEDS ATTENTION", "Synced through", "2026-12-01 (1 day ago)",
                   "Token expires", "in 139 days", "Next  : 2026-12-03 04:00",
                   "2026-12-02  (4 runs)", "HARD"):
        assert needle in out, needle
    assert out.isascii()


def test_report_all_good_and_never_prints_a_token():
    out = _report(task={"state": "Ready", "last": "x", "result": 0, "next": "y"},
                  runs=_runs()[:2])
    assert "ALL GOOD" in out and "IBKR_FLEX_TOKEN=" not in out


def test_report_degrades_gracefully():
    out = _report(state=None, expiry_raw=None, task=None, runs=[])
    assert "unreadable" in out and "not configured" in out
    assert "not available" in out and "no runs found" in out
    assert _report(expiry_raw="garbage")        # bad date must not raise


def test_short_fits_width_without_cutting_words_mid_aside():
    s = "confirmation ingest: 0 rows, 0 new, 0 dupes ignored (preliminary, no clobber)"
    out = sx._short(s)
    assert len(out) <= 70 and out.endswith("ignored")
    assert len(sx._short("x" * 200)) == 70


# --- Task Scheduler bridge ---

def test_task_info_non_windows_is_none(monkeypatch):
    monkeypatch.setattr(sx.sys, "platform", "linux")
    assert sx.task_info() is None


def test_task_info_parses_powershell_json(monkeypatch):
    class R:
        returncode = 0
        stdout = json.dumps({"state": "Ready", "last": "2026-12-02 10:19", "result": 0,
                             "next": "2026-12-03 04:00"})
    monkeypatch.setattr(sx.sys, "platform", "win32")
    monkeypatch.setattr(sx.subprocess, "run", lambda *a, **k: R())
    assert sx.task_info()["next"] == "2026-12-03 04:00"


def test_task_info_failure_returns_none(monkeypatch):
    class R:
        returncode = 1
        stdout = ""
    monkeypatch.setattr(sx.sys, "platform", "win32")
    monkeypatch.setattr(sx.subprocess, "run", lambda *a, **k: R())
    assert sx.task_info() is None

    def boom(*a, **k):
        raise OSError("no powershell")
    monkeypatch.setattr(sx.subprocess, "run", boom)
    assert sx.task_info() is None
