"""Token-expiry reminder: window boundaries, once-per-day prompt, safety.

Pure date logic + injected `interactive`/`wait` — no network, no real Flex.
"""

from __future__ import annotations

import logging
from datetime import date

import pytest

from src import ib_sync, state as st, token_expiry as te
from src.constants import EXPIRY_WARN_DAYS, RC_HARD, RC_OK

TODAY = date(2026, 12, 2)


def _exp(days_left: int) -> str:
    return date.fromordinal(TODAY.toordinal() + days_left).isoformat()


# --- parse / message boundaries ---

def test_parse_blank_is_off():
    assert te.parse_expiry(None) is None
    assert te.parse_expiry("  ") is None


def test_parse_bad_format_raises():
    with pytest.raises(ValueError):
        te.parse_expiry("12/20/2026")


@pytest.mark.parametrize("left,expect", [
    (EXPIRY_WARN_DAYS + 1, None),            # 15 -> silent
    (EXPIRY_WARN_DAYS, "in 14 days"),        # 14 -> first day of the window
    (2, "in 2 days"),
    (1, "tomorrow"),
    (0, "TODAY"),
    (-3, "3 day(s) AGO"),
])
def test_message_boundaries(left, expect):
    msg = te.build_message(date.fromisoformat(_exp(left)), TODAY)
    if expect is None:
        assert msg is None
    else:
        assert expect in msg and "IBKR_FLEX_TOKEN_EXPIRES" in msg


# --- check(): logging + prompt_due ---

def test_check_unconfigured_is_silent(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        assert te.check(None, TODAY, tmp_path / "state.json") is None
    assert not caplog.records


def test_check_outside_window_no_reminder(tmp_path):
    assert te.check(_exp(15), TODAY, tmp_path / "state.json") is None


def test_check_inside_window_logs_and_prompt_due(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        r = te.check(_exp(10), TODAY, tmp_path / "state.json")
    assert r is not None and r.prompt_due
    assert any("[TOKEN]" in rec.getMessage() for rec in caplog.records)


def test_check_bad_format_warns_once_and_never_raises(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        assert te.check("garbage", TODAY, tmp_path / "state.json") is None
    assert any("not YYYY-MM-DD" in rec.getMessage() for rec in caplog.records)


def test_check_corrupt_state_does_not_raise(tmp_path):
    p = tmp_path / "state.json"
    p.write_text("{not json", encoding="utf-8")
    r = te.check(_exp(5), TODAY, p)
    assert r is not None and r.prompt_due


# --- acknowledge(): once per day, TTY only ---

def test_acknowledge_prompts_once_per_day(tmp_path):
    p = tmp_path / "state.json"
    waits: list[int] = []
    wait = lambda: waits.append(1)  # noqa: E731

    r1 = te.check(_exp(5), TODAY, p)
    assert te.acknowledge(r1, TODAY, p, interactive=lambda: True, wait=wait) is True
    assert st.load_state(p).last_expiry_warn_date == TODAY.isoformat()

    r2 = te.check(_exp(5), TODAY, p)            # a later trigger the same day
    assert r2 is not None and not r2.prompt_due
    assert te.acknowledge(r2, TODAY, p, interactive=lambda: True, wait=wait) is False
    assert len(waits) == 1


def test_acknowledge_prompts_again_next_day(tmp_path):
    p = tmp_path / "state.json"
    wait = lambda: None  # noqa: E731
    te.acknowledge(te.check(_exp(5), TODAY, p), TODAY, p, interactive=lambda: True, wait=wait)
    tomorrow = date.fromordinal(TODAY.toordinal() + 1)
    r = te.check(_exp(5), tomorrow, p)
    assert r is not None and r.prompt_due


def test_acknowledge_non_interactive_does_not_consume_the_day(tmp_path):
    p = tmp_path / "state.json"
    r = te.check(_exp(5), TODAY, p)
    assert te.acknowledge(r, TODAY, p, interactive=lambda: False) is False
    assert st.load_state(p).last_expiry_warn_date is None   # still due later today
    assert te.check(_exp(5), TODAY, p).prompt_due


def test_acknowledge_none_reminder_noop(tmp_path):
    assert te.acknowledge(None, TODAY, tmp_path / "state.json", interactive=lambda: True) is False


def test_state_roundtrip_keeps_other_fields(tmp_path):
    p = tmp_path / "state.json"
    st.save_state(st.State(last_success_trade_date="2026-12-01", last_flex_call_ts=123.0), p)
    te.acknowledge(te.check(_exp(5), TODAY, p), TODAY, p,
                   interactive=lambda: True, wait=lambda: None)
    s = st.load_state(p)
    assert s.last_success_trade_date == "2026-12-01" and s.last_flex_call_ts == 123.0


def test_old_state_without_field_loads(tmp_path):
    p = tmp_path / "state.json"
    p.write_text('{"last_success_trade_date": "2026-12-01"}', encoding="utf-8")
    assert st.load_state(p).last_expiry_warn_date is None


# --- main() wiring ---

@pytest.fixture
def wired(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "IBKR_FLEX_TOKEN=t\nIBKR_FLEX_QUERY_ID=1\n"
        f"IBKR_FLEX_TOKEN_EXPIRES={date.today().isoformat()}\n", encoding="utf-8")
    monkeypatch.setattr(ib_sync, "_setup_logging", lambda *a, **k: tmp_path / "x.log")
    monkeypatch.setattr(ib_sync, "STATE_PATH", tmp_path / "state.json")
    calls: list[int] = []
    monkeypatch.setattr(te, "acknowledge", lambda *a, **k: calls.append(1))
    return env, calls


def test_main_acknowledges_after_ok_run(monkeypatch, wired):
    env, calls = wired
    monkeypatch.setattr(ib_sync, "run", lambda **k: RC_OK)
    assert ib_sync.main(["--env", str(env)]) == RC_OK
    assert calls == [1]


def test_main_skips_prompt_on_hard_failure(monkeypatch, wired):
    env, calls = wired
    monkeypatch.setattr(ib_sync, "run", lambda **k: RC_HARD)   # .bat pauses instead
    assert ib_sync.main(["--env", str(env)]) == RC_HARD
    assert calls == []
