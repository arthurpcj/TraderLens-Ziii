"""Token-expiry reminder: window boundaries and safety (pure date logic)."""

from __future__ import annotations

import logging
from datetime import date

import pytest

from src import state as st, token_expiry as te
from src.constants import EXPIRY_WARN_DAYS

TODAY = date(2026, 12, 2)


def _exp(days_left: int) -> str:
    return date.fromordinal(TODAY.toordinal() + days_left).isoformat()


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


def test_message_is_ascii_only():
    # cp936 consoles / logs mangle non-ASCII dashes
    assert te.build_message(date.fromisoformat(_exp(-1)), TODAY).isascii()


def test_check_unconfigured_is_silent(caplog):
    with caplog.at_level(logging.WARNING):
        assert te.check(None, TODAY) is None
    assert not caplog.records


def test_check_outside_window_is_none():
    assert te.check(_exp(15), TODAY) is None


def test_check_inside_window_logs_and_returns_message(caplog):
    with caplog.at_level(logging.WARNING):
        msg = te.check(_exp(10), TODAY)
    assert msg and "in 10 days" in msg
    assert any("[TOKEN]" in r.getMessage() for r in caplog.records)


def test_check_bad_format_warns_and_never_raises(caplog):
    with caplog.at_level(logging.WARNING):
        assert te.check("garbage", TODAY) is None
    assert any("not YYYY-MM-DD" in r.getMessage() for r in caplog.records)


def test_old_state_without_new_fields_loads(tmp_path):
    p = tmp_path / "state.json"
    p.write_text('{"last_success_trade_date": "2026-12-01"}', encoding="utf-8")
    s = st.load_state(p)
    assert s.last_expiry_warn_date is None
    assert s.last_hard_alert_date is None
    assert s.last_stale_alert_date is None
