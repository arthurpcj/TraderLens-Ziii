# Changelog

All notable changes to TraderLens are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project (loosely) follows [Semantic Versioning](https://semver.org/).
The CSV export schema carries its own independent version (v1.0,
12 columns, frozen).

---

## [Unreleased]

### Added

- **Quickstart guide** — `docs/guides/QUICKSTART.md` walks a new user from
  install through both Flex queries (with the exact fields the parser reads),
  `.env`, the first sync and the first report. Screenshots still to come.
- **Configurable CSV export list** — set `TRADERLENS_EXPORT_UNDERLYINGS` in
  `.env` (comma-separated, e.g. `NQ,MNQ,ES,MES,CL`) to choose which futures
  land in the CSV export. Unset keeps the old NQ/MNQ/ES/MES default. SQLite
  and the HTML report are unchanged: they always keep every trade.

### Changed

- **Windows scheduled task works in any time zone** — trigger times are now
  anchored to NY time and converted to the PC's local time at registration
  (winter and summer merged). On a UTC+8 machine the result is the same five
  times as before; elsewhere the task now actually hits the post-close and
  Activity slots. Re-run `scripts\register_ib_sync_task.ps1` to apply.
- **README** — leads with who it is for, a live demo link and the quickstart.
- **requirements.txt** — `gspread` and `google-auth` commented out until the
  v2 Google Sheets sync ships; nothing in `src/` imports them.

---

## [1.5.0] - 2026-12-02

### Added

- **Status screen** — double-click `scripts\status.bat` (or run
  `python -m src.status`) for a one-page view: an `ALL GOOD` / `NEEDS
  ATTENTION` verdict, how far the archive is synced, last error, days until
  the token expires, Task Scheduler's last/next run, and each run of the last
  few days with a one-line outcome. Read-only; no Flex call.
- **Token-expiry reminder** — set `IBKR_FLEX_TOKEN_EXPIRES=YYYY-MM-DD` in `.env`
  and, within 14 days of that date, runs log a reminder and you are shown it
  once per day. Optional; unset = no change in behavior.
- **Windowless scheduled runs (Windows)** — the scheduled task now runs
  `pythonw` directly, so normal runs show no console window and no longer
  steal focus. A native dialog appears only when you need to act — a failed
  sync (exit code 3), a token about to expire, or no successful sync for more
  than 7 days (with a "possible missing days" hint beyond the 30-day Flex
  window) — at most once per kind per day, merged into one message. Manual
  terminal runs keep the console behavior, and `run_ib_sync.bat` still holds
  its window open on exit code 3. The fixed 30 s boot sleep is replaced by a
  DNS poll (`--wait-network`, no contact with IBKR). The task's run-time limit
  is 12 hours so a dialog waiting for you is not killed; re-run
  `scripts\register_ib_sync_task.ps1` (admin) to switch an existing task.

### Fixed

- **Leftover pre-rename scheduled task** — `scripts\register_ib_sync_task.ps1`
  now also removes the old `TradeLens IB Sync` task (the console `.bat`
  version from before the TradeLens → TraderLens rename) if it is still
  registered. Left in place it fired on the same triggers as the new task,
  showing a console window and running a redundant second sync each day. It
  is removed only when its action points at `run_ib_sync.bat`; a same-named
  unrelated task is never touched.

---

## [1.4.0] - 2026-09-29

### Added

- **Entry / exit fill price in the trade views** — the detail table (and its
  CSV / Excel download) and the calendar day drill-down now show the price you
  entered and exited at, so you can cross-reference the chart and study slippage
  away from the tool. Prices render at each instrument's native tick width
  (index futures 1–2 dp, FX futures 4 dp); a multi-fill order shows its
  quantity-weighted average fill. Display-only — the frozen MTS CSV export is
  untouched.

### Fixed

- **Round-trip pairing for evening/overnight futures fills** — a fill placed
  in the evening (CME's next-session convention) could occasionally be
  matched against the wrong opening leg, showing as a multi-day trade with
  the wrong dates and P&L. Round-trips now always pair same-session fills
  first, and legs are sorted in true chronological order. A cross-check
  against IB's own realized-P&L figure flags any residual mismatch in the
  report instead of failing silently (futures only — stock cost-basis
  accounting can legitimately differ).
- **Instrument multiplier precision** — a fractional contract multiplier
  (e.g. a $0.50/point micro future) was silently truncated to 0, zeroing
  that contract's P&L. Now parsed as a float.
- **Options no longer leak into the archive** — an options execution was
  occasionally misclassified as a futures or stock trade (both carry an
  expiry date). Options remain out of scope for this tool and are now
  correctly excluded.

## [1.3.0] - 2026-06-10

**R-multiple — read every trade as a multiple of the risk you planned, not
just dollars.** Add one optional number per trade (your initial stop) and the
whole pivot gains a risk-normalized lens: which setups actually pay *per unit
of risk*, how often you let a loser run past the −1R line you drew, and where
your edge really lives once position size is taken out of the picture. It is a
pure analytics layer — no change to the fact layer, the SQLite archive, or the
frozen MTS CSV export.

### Added — R-multiple (FR-PIVOT-10)

R = profit ÷ planned risk, where the planned risk is reconstructed from a new
optional annotation. R is woven into the existing pivot as a *dimension*
(never a unit toggle) plus one focus chart.

- **`planned_stop` annotation column** (FR-PIVOT-3b) — an optional initial
  stop price per entry in `annotations.csv` (surfaced in the review flow and
  `--tag-template`). `realized_risk = |entry − planned_stop| × qty ×
  multiplier`; `R = pnl ÷ realized_risk`. Old annotation files without the
  column load unchanged; the value is preserved across template refreshes.
- **R as a dimension** — colored R chips beside the dollar Expectancy /
  Avg win / Avg loss, a by-setup `Exp R` column, and a sortable detail `R`
  column (also in the detail CSV export). All aggregates are computed over
  the subset that has a planned stop, with an always-visible coverage badge
  (global + per-setup) — never silently mixing covered and uncovered trades.
- **R distribution focus chart** — beeswarm dots (one per round-trip) over a
  faint histogram, with a −1R discipline floor and the mean line. Hover
  identifies the trade; clicking a dot, or the "N blew through −1R" link,
  drills that cohort (with the dollars lost beyond plan) into a panel below.
- **Equity-curve interactivity** — hover crosshair + tooltip (the trade at
  that point, plus running $ and running R); click drills that trade.
- Invalid stops (zero distance, wrong side, non-positive) are excluded from R
  and counted in a quiet warning rather than polluting the −1R floor. When no
  trade in view carries a stop, the whole R surface recedes to one muted line
  pointing at the `planned_stop` column — informative, never nagging.

### Boundary

- The MTS CSV export is byte-for-byte unchanged — `planned_stop` is
  internal-only and never reaches the frozen 12-column v1.0 schema (locked
  by a regression test).

## [1.2.0] - 2026-06-03

Local pivot analytics gains two user-facing features — a windowed
calendar and one-click detail CSV export — plus multi-fill order
coalescing across the pivot and the MTS export.

### Added — Pivot analytics

- **Calendar windowed viewport** (FR-PIVOT-8) — the calendar now shows
  one month at a time with a constant column width and stable layout,
  instead of stretching across the whole history. `←` / `→` step through
  months as a pure view change (no data recompute); changing a filter
  gently re-anchors to a month that has data rather than landing on a
  blank window. Driven by pure functions `_calendar_window` /
  `_resolve_anchor` (unit-tested).
- **Detail CSV export** (FR-PIVOT-4.5) — a `⬇ CSV` button on the detail
  table downloads the *currently filtered* rows as CSV (client-side
  Blob, no server, respects the active filter state).

### Added — Pipeline

- **Multi-fill order coalescing** (FR-PIVOT-2c) — multiple fills of a
  single order now collapse into one trade (quantity-weighted VWAP,
  keyed on `order_id` with a same-second fallback; mixed
  side / open-close / date are refused). Applied before round-trip
  pairing in both the pivot and the exporter. The MTS CSV export is now
  order-level (one row per order, total quantity) — the 12-column v1.0
  schema is unchanged, so downstream consumers need no changes.
- **Activity self-heal upsert** — the T+1 Activity feed now backfills
  `order_id` and unifies native IB fields on existing rows via
  `ON CONFLICT DO UPDATE`; same-day Confirmation rows stay
  `INSERT OR IGNORE` and never overwrite. User/audit columns
  (annotations, category, timestamps) are never touched.

### Added — Documentation

- Bilingual README — [`README_cn.md`](README_cn.md) (中文) cross-linked
  with the English README as a dual-language front door.

### Changed

- Pivot header revamp — two-column header layout and a wider equity
  curve (860 → 1180 px). `pivot.generate()` gains a read-only mode so the
  demo renders with zero side effects on the source database.

### Fixed

- Calendar rendered on a single squashed row in some reports
  (`.cal-wrap` now `nowrap` + `overflow-x`).

## [1.1.0] - 2026-05-29

Humanises the public face of TraderLens and adds first-class
macOS + Linux support. 100% backward compatible — no `src/` changes;
every existing Windows entry point is unchanged.

### Added

- macOS + Linux first-class support: bash wrappers
  ([`scripts/run_ib_sync.sh`](scripts/run_ib_sync.sh),
  [`scripts/review.sh`](scripts/review.sh)), a macOS launchd installer
  ([`scripts/install-launchd-task.sh`](scripts/install-launchd-task.sh),
  idempotent + timezone-agnostic), and documented `cron` / `systemd
  timer` templates. Executable bit (`100755`) set in the git index.
- Zero-setup [`demo.html`](demo.html) — a top-level, ~440 KB
  self-contained file (jQuery + PivotTable.js inlined). Double-click to
  open; no Python, no broker token, and it never touches `data/`.

### Changed

- README user-value rewrite — "Who is this for?", a "Privacy and data
  ownership" section listing every network call, and a broker-agnostic
  roadmap (Interactive Brokers reframed as the first adapter).
- Stronger [DISCLAIMER](DISCLAIMER.md) — a "Data integrity and other
  software" section, plus an explicit acceptance line in the README.
- MTS cross-project plumbing relocated from public `docs/specs/` to
  private local storage (off-GitHub, zero loss).

### CI

- New `lint-line-endings` job preventing CRLF/LF mismatch from breaking
  `.bat` / `.ps1` / `.sh` scripts.

## [1.0.0] - 2026-05-28

Initial public release.

### Added — Pipeline

- IBKR Activity Flex Web Service ingestion (Token + Query ID, two-step
  `SendRequest → poll → GetStatement` envelope, stdlib `requests` only).
- Same-day Trade Confirmation ingestion (`<TradeConfirm>`) for fills that
  haven't yet appeared in the Activity feed. `data_source` column
  distinguishes the two; `tradeID` consistency makes them merge into one
  table.
- XML parsing via stdlib `xml.etree.ElementTree` — robust to extra fields,
  field reorder, missing optional fields. Critical-field absence skips that
  row with a WARN, never aborts the batch.
- SQLite archive (20 columns including `asset_type`, `data_source`,
  `order_ref`), `INSERT OR IGNORE` for idempotency. Additive migrations
  handle pre-spike-002 databases.
- 12-column CSV export (v1.0, frozen) covering NQ/MNQ/ES/MES futures.
  Schema-stable for machine consumption by downstream tools.
- Per-trade-date state machine for the `category` column
  (`PAPER_AUTO` ↔ `MTS_CONFIRMED`), driven by the local annotation
  layer (setup_tag / score / notes on the opening trade_id).
- `--lookback N` re-export window so re-annotated dates flow through
  to the CSV without re-fetching from the broker.

### Added — Local analytics

- Self-contained HTML pivot generator (`src/pivot.py`), one file, no
  server. Includes KPI block, equity curve (with date ticks), calendar
  heatmap (6-col Mon-Fri+Sun), by-setup scoring, fully filter-linked
  detail table.
- Round-trip pairing (`src/roundtrip.py`) connects open/close legs for
  derived metrics (PnL, hold time, intraday vs swing).
- Tier-1 pivot UX: shared filter state across all five views, sticky top
  bar, responsive CSS Grid layout, date filter (chips + from/to + arrow
  nav + calendar drag-select), streak metric filter-aware, default
  pivot = EntryHour × Result.
- One-shot review flow (`scripts/review.bat`, `--review-flow`): four
  manual steps collapsed into one entry point.
- Local CSV annotation layer (`data/annotations.csv`, 10 cols, keyed by
  opening trade_id). Decoupled from the immutable IB-fact SQLite layer
  so re-fetching never overwrites user notes.

### Added — Reliability

- Two-layer Flex throttle gate (`MIN_INTERVAL_SEC=600`,
  `PENALTY_BOX_SEC=1800`). `1018` → exit immediately + arm the gate; never
  blind-retry. See [ADR-002](docs/decisions/002-flex-rate-limit-policy.md).
- Granular exit codes for schedulers and wrappers: `0` OK / idle,
  `2` RETRYABLE (throttle / network), `3` HARD (auth / token).
- NY-weekend skip in the scheduler — avoids wasted Flex calls when no
  trading session is active.
- State persistence (`data/state.json`): backfill window, last successful
  trade date, throttle gate timestamps, last error.

### Added — Tooling

- Windows Task Scheduler self-elevating registration script
  (`scripts/register_ib_sync_task.ps1`). Single `--mode auto` task,
  five trigger times mapped to NY 04:00 / 05:00 / 08:00 / 09:00 / 10:00.
- Test suite covering state, Flex client, parser (Activity +
  Confirmation, plus robustness suites), SQLite store, exporter and
  state machine, annotations, pivot, round-trip, overlap, timezone,
  and end-to-end integration.

### Added — Documentation

- [SPEC_Code_Review.md](docs/specs/SPEC_Code_Review.md) — pre-implementation
  review checklist used in the project.
- [OPERATIONS.md](docs/guides/OPERATIONS.md) — end-user operations manual.
- ADRs:
  [001 drop ibflex](docs/decisions/001-drop-ibflex.md),
  [002 Flex rate-limit policy](docs/decisions/002-flex-rate-limit-policy.md),
  [003 license = AGPL-3.0](docs/decisions/003-license-agpl-3.0.md).
- Spike 001 (Flex connectivity verification, passed).
- [CONTRIBUTING.md](CONTRIBUTING.md), [DISCLAIMER.md](DISCLAIMER.md),
  this CHANGELOG.

### Project setup

- License: [AGPL-3.0](LICENSE).
- stdlib-first ethos — `requests` is the only runtime dependency.

---

*Pre-1.0 development history (M0 → M5, 2026-05-20 → 2026-05-28) is
preserved in the git log of the `release/v1-public-prep` branch; the
public `main` branch starts cleanly from v1.0.0.*
