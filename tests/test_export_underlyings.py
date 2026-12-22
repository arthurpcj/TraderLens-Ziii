"""TRADERLENS_EXPORT_UNDERLYINGS: which futures roots land in the CSV export."""

from __future__ import annotations

from src.constants import TARGET_UNDERLYINGS
from src.ib_sync import EXPORT_UNDERLYINGS_ENV, get_export_underlyings


def test_default_when_unset(tmp_path, monkeypatch):
    monkeypatch.delenv(EXPORT_UNDERLYINGS_ENV, raising=False)
    assert get_export_underlyings(tmp_path / "missing.env") == TARGET_UNDERLYINGS


def test_default_when_blank(tmp_path, monkeypatch):
    monkeypatch.delenv(EXPORT_UNDERLYINGS_ENV, raising=False)
    env = tmp_path / ".env"
    env.write_text(f"{EXPORT_UNDERLYINGS_ENV}= , ,\n", encoding="utf-8")
    assert get_export_underlyings(env) == TARGET_UNDERLYINGS


def test_env_file_parsed_upper_trimmed_deduped(tmp_path, monkeypatch):
    monkeypatch.delenv(EXPORT_UNDERLYINGS_ENV, raising=False)
    env = tmp_path / ".env"
    env.write_text(f'{EXPORT_UNDERLYINGS_ENV}="nq, MES ,cl,NQ"\n', encoding="utf-8")
    assert get_export_underlyings(env) == ("NQ", "MES", "CL")


def test_process_environment_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv(EXPORT_UNDERLYINGS_ENV, "GC,MGC")
    assert get_export_underlyings(tmp_path / "missing.env") == ("GC", "MGC")


def test_env_file_wins_over_process_environment(tmp_path, monkeypatch):
    monkeypatch.setenv(EXPORT_UNDERLYINGS_ENV, "GC")
    env = tmp_path / ".env"
    env.write_text(f"{EXPORT_UNDERLYINGS_ENV}=CL\n", encoding="utf-8")
    assert get_export_underlyings(env) == ("CL",)
