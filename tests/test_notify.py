"""notify.dispatch: one merged message, once per kind per day, tty vs windowless."""

from __future__ import annotations

import sys
from datetime import date, timedelta

from src import notify as nt, state as st

TODAY = date(2026, 12, 2)
HARD = nt.Notice(nt.KIND_HARD, "HARD-MSG")
EXPIRY = nt.Notice(nt.KIND_EXPIRY, "EXPIRY-MSG")
STALE = nt.Notice(nt.KIND_STALE, "STALE-MSG")


class Rec:
    """Records dialog/console calls."""
    def __init__(self, ok: bool = True):
        self.ok = ok
        self.dialogs: list[str] = []
        self.consoles: list[str] = []

    def dialog(self, title, msg):
        self.dialogs.append(msg)
        return self.ok

    def console(self, msg):
        self.consoles.append(msg)
        return True


def _run(notices, p, rec, *, tty=False, today=TODAY):
    return nt.dispatch(notices, today, p, interactive=lambda: tty,
                       console=rec.console, dialog=rec.dialog)


def test_nothing_due_shows_nothing(tmp_path):
    rec = Rec()
    assert _run([], tmp_path / "s.json", rec) is False
    assert rec.dialogs == [] and rec.consoles == []


def test_three_notices_merge_into_one_dialog(tmp_path):
    rec = Rec()
    assert _run([HARD, EXPIRY, STALE], tmp_path / "s.json", rec) is True
    assert len(rec.dialogs) == 1
    for m in ("HARD-MSG", "EXPIRY-MSG", "STALE-MSG"):
        assert m in rec.dialogs[0]


def test_each_kind_once_per_day(tmp_path):
    p = tmp_path / "s.json"
    rec = Rec()
    _run([HARD, EXPIRY, STALE], p, rec)
    assert _run([HARD, EXPIRY, STALE], p, rec) is False        # later trigger, same day
    assert len(rec.dialogs) == 1
    s = st.load_state(p)
    assert (s.last_hard_alert_date, s.last_expiry_warn_date, s.last_stale_alert_date) == \
        (TODAY.isoformat(),) * 3


def test_kinds_are_independent(tmp_path):
    p = tmp_path / "s.json"
    rec = Rec()
    _run([EXPIRY], p, rec)
    _run([EXPIRY, HARD], p, rec)           # only HARD is new today
    assert len(rec.dialogs) == 2
    assert "HARD-MSG" in rec.dialogs[1] and "EXPIRY-MSG" not in rec.dialogs[1]


def test_shows_again_next_day(tmp_path):
    p = tmp_path / "s.json"
    rec = Rec()
    _run([HARD], p, rec)
    assert _run([HARD], p, rec, today=TODAY + timedelta(days=1)) is True
    assert len(rec.dialogs) == 2


def test_dialog_unavailable_does_not_consume_the_day(tmp_path):
    p = tmp_path / "s.json"
    assert _run([HARD], p, Rec(ok=False)) is False
    assert st.load_state(p).last_hard_alert_date is None
    rec = Rec()
    assert _run([HARD], p, rec) is True      # still due later the same day


def test_tty_uses_console_and_skips_hard(tmp_path):
    p = tmp_path / "s.json"
    rec = Rec()
    assert _run([HARD, EXPIRY], p, rec, tty=True) is True
    assert rec.dialogs == []
    assert "EXPIRY-MSG" in rec.consoles[0] and "HARD-MSG" not in rec.consoles[0]
    assert st.load_state(p).last_hard_alert_date is None      # hard not consumed in a terminal


def test_tty_hard_only_shows_nothing(tmp_path):
    rec = Rec()
    assert _run([HARD], tmp_path / "s.json", rec, tty=True) is False
    assert rec.consoles == [] and rec.dialogs == []


def test_preserves_other_state_fields(tmp_path):
    p = tmp_path / "s.json"
    st.save_state(st.State(last_success_trade_date="2026-12-01", last_flex_call_ts=9.0), p)
    _run([EXPIRY], p, Rec())
    s = st.load_state(p)
    assert s.last_success_trade_date == "2026-12-01" and s.last_flex_call_ts == 9.0


def test_corrupt_state_does_not_raise_and_still_shows(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{nope", encoding="utf-8")
    rec = Rec()
    assert _run([HARD], p, rec) is True


def test_dialog_exception_is_swallowed(tmp_path):
    def boom(t, m):
        raise RuntimeError("x")
    assert nt.dispatch([HARD], TODAY, tmp_path / "s.json",
                       interactive=lambda: False, dialog=boom) is False


def test_non_windows_messagebox_returns_false(monkeypatch):
    monkeypatch.setattr(nt.sys, "platform", "linux")
    assert nt._messagebox("t", "m") is False


def test_messagebox_zero_return_is_failure_and_does_not_consume_the_day(monkeypatch, tmp_path):
    import types
    fake = types.SimpleNamespace(windll=types.SimpleNamespace(
        user32=types.SimpleNamespace(MessageBoxW=lambda *a: 0)))
    monkeypatch.setattr(nt.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "ctypes", fake)
    assert nt._messagebox("t", "m") is False
    p = tmp_path / "s.json"
    assert nt.dispatch([HARD], TODAY, p, interactive=lambda: False) is False
    assert st.load_state(p).last_hard_alert_date is None
