# TraderLens Quickstart

From zero to your own report in about 10 minutes, most of it spent in
IBKR Client Portal. If you only want to see what the report looks like,
open the [live demo](https://arthurpcj.github.io/TraderLens-Ziii/demo.html)
instead; nothing to install.

<!-- TODO(Arthur): the live demo link works once GitHub Pages is turned on
     (Settings → Pages → Deploy from branch → main / root). -->

You need:

- Python 3.10 or newer
- An Interactive Brokers account (live or paper) with Client Portal access
- About 10 minutes

---

## 1. Install

**Windows (PowerShell)**

```powershell
git clone https://github.com/arthurpcj/TraderLens-Ziii.git
cd TraderLens-Ziii
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

**macOS / Linux**

```bash
git clone https://github.com/arthurpcj/TraderLens-Ziii.git
cd TraderLens-Ziii
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

No git? Use the green **Code → Download ZIP** button on GitHub and unzip it.

---

## 2. Turn on Flex Web Service and copy your token

In IBKR Client Portal:

1. Open **Settings → Account Settings** and find **Flex Web Service**.
2. Turn it on and generate a token. Copy the token and note its
   expiry date.

<!-- TODO(Arthur): screenshot of the Flex Web Service configuration page,
     account number blurred. Save as assets/quickstart/01-flex-token.png -->

The token is read-only: it can download reports, it cannot place orders
or move money.

---

## 3. Create the Activity Flex Query (required)

This is the T+1 feed: complete, settled trades for each day, available
around 20:10 New York time.

1. Go to **Performance & Reports → Flex Queries** and create a new
   **Activity Flex Query**. Any name works, for example `TraderLens Daily`.
2. Set **Format = XML** and **Period = Last 30 Days**.
3. Add the **Trades** section with level of detail **Executions**.
4. Tick the fields below. "Select all" in the Trades section is the
   easiest way and is fine.
5. Save and copy the **Query ID** (a number).

| Field | Why TraderLens needs it |
|---|---|
| Trade ID, Trade Date, Date/Time | Identify and order each fill (**required**) |
| Underlying Symbol, Buy/Sell, Quantity | What you traded and which way (**required**) |
| Trade Price, Open/Close Indicator | Pairing fills into round trips (**required**) |
| IB Commission, FIFO P/L Realized | Net P&L per trade |
| IB Order ID | Groups partial fills of one order |
| Asset Category, Expiry, Multiplier, Put/Call | Futures and options handling |
| Order Reference, Notes/Codes | Optional: your own order tags show up as setups |

<!-- TODO(Arthur): screenshot of the Trades section with Executions selected.
     Save as assets/quickstart/02-activity-query.png -->

---

## 4. Create the Trade Confirmation Flex Query (needed for automatic runs)

This is the same-day feed: today's fills shortly after the close. The
scheduled task (`--mode auto`) uses it and stops with "Missing
IBKR_FLEX_QUERY_ID_CONFIRMATION" if it is not set. If you only plan to
sync by hand once a day, you can skip this step.

1. In **Flex Queries**, create a new **Trade Confirmation Flex Query**.
2. Set **Format = XML** and a period that includes today's trades.
3. Tick the trade fields: Trade ID, Trade Date, Date/Time, Underlying
   Symbol, Buy/Sell, Quantity, Price, Commission, Code, Order ID, Asset
   Category, Expiry, Multiplier, Order Reference, Notes.
4. Save and copy its **Query ID**.

<!-- TODO(Arthur): confirm the period option name you use and add a
     screenshot. Save as assets/quickstart/03-confirmation-query.png -->

---

## 5. Fill in `.env`

Open `.env` in any text editor:

```
IBKR_FLEX_TOKEN=paste-your-token
IBKR_FLEX_QUERY_ID=activity-query-id
IBKR_FLEX_QUERY_ID_CONFIRMATION=confirmation-query-id
IBKR_FLEX_TOKEN_EXPIRES=2027-06-30
```

`.env` is gitignored and never leaves your machine. The expiry line is
optional; with it, TraderLens reminds you 14 days before the token runs
out.

---

## 6. First sync

**Windows:** double-click `scripts\run_ib_sync.bat`
**macOS / Linux:** `bash scripts/run_ib_sync.sh`

The first run downloads the last 30 days into `data/trades.sqlite`.

> **Wait 10 minutes between Flex calls.** IBKR enforces this limit and
> can ban an IP that keeps ignoring it. TraderLens refuses to call
> sooner, and clicking **Run** on the Flex Queries web page counts as a
> call too. If the script says it is throttled, wait and try again later.

---

## 7. See your report

**Windows:** `scripts\review.bat`
**macOS / Linux:** `bash scripts/review.sh`

This opens `data/annotations.csv` so you can tag your trades:

- `setup_tag`: which setup or strategy the trade was
- `score`: how well you executed it
- `planned_stop`: the stop price you planned at entry. Fill this in to
  see R-multiple.

Save, press Enter in the terminal, and the HTML report opens in your
browser. Every column is optional; an empty file still gives you the
equity curve, calendar and P&L views.

---

## 8. Make it automatic

Register the scheduled task once and forget about it:
[OPERATIONS.md §3](OPERATIONS.md#3-automatic-runs-register--unregister-the-scheduled-task).

---

## Something went wrong?

| You see | Likely cause | Fix |
|---|---|---|
| `Missing IBKR_FLEX_TOKEN / IBKR_FLEX_QUERY_ID` | `.env` not filled in, or saved as `.env.txt` | Step 5; check the file name |
| `Missing ... IBKR_FLEX_QUERY_ID_CONFIRMATION` | Automatic run without the Confirmation query | Step 4 |
| Throttled / error 1018 | Two Flex calls within 10 minutes | Wait 30 minutes, run once |
| `0 trades` | No fills in the query's period | Check the period in step 3; run the query on the web page once and look |
| Report is missing some trades | Field not ticked in the query | Step 3 field table |

Still stuck? [Open an issue](https://github.com/arthurpcj/TraderLens-Ziii/issues)
with the last 40 lines of `logs/ib_sync_*.log`, with your token and
account number removed.
