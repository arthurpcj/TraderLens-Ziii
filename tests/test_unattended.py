"""Unattended-run behavior in ib_sync: staleness notice, network wait, windowless
logging, and the main() wiring of notices. Mock-only: no network, no Flex."""

from __future__ import annotations

import logging
import sys
from datetime import date

import pytest

from src import ib_sync, notify, state as st
from src.constants import RC_HARD, RC_OK, RC_RETRYABLE

TODAY = date(2026, 12, 2)


def _state(days_ago: int | None) -> st.State:
    if days_ago is None:
        return st.State()
    last = date.fromordinal(TODAY.toordinal() - days_ago).isoformat()
    return st.State(last_success_trade_date=last)


# --- staleness (>7 days; >30 adds the data-gap hint; never-succeeded silent) ---

@pytest.mark.parametrize("days,expect", [(7, None), (8, "[STALE]"), (30, "[STALE]"), (31, "[STALE]")])
def test_stale_thresholds(days, expect):
    msg = ib_sync._stale_message(_state(days), TODAY)
    assert (msg is None) if expect is None else (expect in msg)


def test_stale_gap_hint_only_beyond_flex_window():
    assert "Activity Statement" not in ib_sync._stale_message(_state(30), TODAY)
    assert "Activity Statement" in ib_sync._stale_message(_state(31), TODAY)


def test_stale_never_succeeded_is_silent():
    assert ib_sync._stale_message(_state(None), TODAY) is None


# --- hard message ---

def test_hard_message_includes_last_error(tmp_path):
    p = tmp_path / "s.json"
    st.save_state(st.State(last_error="AUTH:1012"), p)
    msg = ib_sync._hard_message(p)
    assert "AUTH:1012" in msg and "IBKR_FLEX_TOKEN_EXPIRES" in msg


def test_hard_message_tolerates_missing_or_corrupt_state(tmp_path):
    assert "FAILED" in ib_sync._hard_message(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{x", encoding="utf-8")
    assert "FAILED" in ib_sync._hard_message(bad)


# --- network wait (injected resolver/clock; no real DNS) ---

def test_network_ready_immediately_does_not_sleep():
    sleeps: list[float] = []
    ok = ib_sync.wait_for_network(resolve=lambda *a: None, sleep=sleeps.append, clock=lambda: 0.0)
    assert ok is True and sleeps == []


def test_network_waits_then_settles():
    calls = {"n": 0}
    sleeps: list[float] = []

    def resolve(*a):
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError("no dns")

    t = {"v": 0.0}
    ok = ib_sync.wait_for_network(
        resolve=resolve, sleep=lambda s: (sleeps.append(s), t.__setitem__("v", t["v"] + s)),
        clock=lambda: t["v"], interval=2, settle=5, timeout=30,
    )
    assert ok is True and sleeps == [2, 2, 5]      # two polls, then the settle


def test_network_timeout_returns_false_and_does_not_raise(caplog):
    t = {"v": 0.0}

    def sleep(s):
        t["v"] += s

    def resolve(*a):
        raise OSError("down")

    with caplog.at_level(logging.WARNING):
        ok = ib_sync.wait_for_network(resolve=resolve, sleep=sleep,
                                      clock=lambda: t["v"], interval=2, timeout=10)
    assert ok is False and t["v"] >= 10
    assert any("network not ready" in r.getMessage() for r in caplog.records)


# --- windowless (pythonw): no stderr -> file handler only ---

def test_setup_logging_without_stderr(monkeypatch, tmp_path):
    root = logging.getLogger()
    saved, saved_level = root.handlers[:], root.level
    for h in saved:
        root.removeHandler(h)
    monkeypatch.setattr(sys, "stderr", None)
    try:
        ib_sync._setup_logging(tmp_path)
        kinds = {type(h).__name__ for h in root.handlers}
        assert "FileHandler" in kinds and "StreamHandler" not in kinds
    finally:
        for h in root.handlers[:]:
            root.removeHandler(h)
            h.close()
        for h in saved:
            root.addHandler(h)
        root.setLevel(saved_level)


# --- main() wiring ---

@pytest.fixture
def wired(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("IBKR_FLEX_TOKEN=t\nIBKR_FLEX_QUERY_ID=1\n", encoding="utf-8")
    monkeypatch.setattr(ib_sync, "_setup_logging", lambda *a, **k: tmp_path / "x.log")
    state_path = tmp_path / "state.json"
    monkeypatch.setattr(ib_sync, "STATE_PATH", state_path)
    seen: list[list[notify.Notice]] = []
    monkeypatch.setattr(notify, "dispatch", lambda notices, *a, **k: seen.append(list(notices)))
    return env, state_path, seen


def _kinds(seen):
    return [n.kind for batch in seen for n in batch]


def test_main_ok_run_shows_nothing(monkeypatch, wired):
    env, _, seen = wired
    monkeypatch.setattr(ib_sync, "run", lambda **k: RC_OK)
    assert ib_sync.main(["--env", str(env)]) == RC_OK
    assert _kinds(seen) == []


def test_main_hard_failure_notifies(monkeypatch, wired):
    env, _, seen = wired
    monkeypatch.setattr(ib_sync, "run", lambda **k: RC_HARD)
    assert ib_sync.main(["--env", str(env)]) == RC_HARD
    assert _kinds(seen) == [notify.KIND_HARD]


def test_main_retryable_is_silent(monkeypatch, wired):
    env, _, seen = wired
    monkeypatch.setattr(ib_sync, "run", lambda **k: RC_RETRYABLE)
    assert ib_sync.main(["--env", str(env)]) == RC_RETRYABLE
    assert _kinds(seen) == []


def test_main_expiry_and_stale_merge_into_one_dispatch(monkeypatch, wired):
    env, state_path, seen = wired
    env.write_text(env.read_text() + f"IBKR_FLEX_TOKEN_EXPIRES={date.today().isoformat()}\n",
                   encoding="utf-8")
    st.save_state(st.State(last_success_trade_date="2020-01-01"), state_path)
    monkeypatch.setattr(ib_sync, "run", lambda **k: RC_RETRYABLE)
    ib_sync.main(["--env", str(env)])
    assert len(seen) == 1
    assert set(_kinds(seen)) == {notify.KIND_EXPIRY, notify.KIND_STALE}


def test_main_wait_network_flag(monkeypatch, wired):
    env, _, _ = wired
    called = []
    monkeypatch.setattr(ib_sync, "wait_for_network", lambda **k: called.append(1) or True)
    monkeypatch.setattr(ib_sync, "run", lambda **k: RC_OK)
    ib_sync.main(["--env", str(env), "--wait-network"])
    ib_sync.main(["--env", str(env)])
    assert called == [1]


def test_main_missing_credentials_alerts_and_keeps_exit_semantics(monkeypatch, wired):
    env, _, seen = wired
    env.write_text("", encoding="utf-8")
    monkeypatch.delenv("IBKR_FLEX_TOKEN", raising=False)
    monkeypatch.delenv("IBKR_FLEX_QUERY_ID", raising=False)
    with pytest.raises(SystemExit) as ei:
        ib_sync.main(["--env", str(env)])
    assert isinstance(ei.value.code, str)               # still a message-exit (code 1)
    assert _kinds(seen) == [notify.KIND_HARD]


def test_main_unexpected_error_before_run_is_hard_and_alerts(monkeypatch, wired):
    env, _, seen = wired

    def boom(*a, **k):
        raise RuntimeError("kaput")
    monkeypatch.setattr(ib_sync, "get_credentials", boom)
    assert ib_sync.main(["--env", str(env)]) == RC_HARD
    assert _kinds(seen) == [notify.KIND_HARD]
    assert "kaput" in seen[0][0].message
