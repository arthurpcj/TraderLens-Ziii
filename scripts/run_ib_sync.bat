@echo off
REM TraderLens project entry point.
REM Runs the ib_sync main flow: fetch IBKR Flex -> SQLite archive -> CSV export.
REM
REM Exit code (propagated as %ERRORLEVEL%):
REM   0 = OK / idle  (success, nothing to do, graceful backoff)
REM   2 = RETRYABLE  (throttle / server-busy / network -- caller may retry later)
REM   3 = HARD       (token / auth expired or unexpected -- window stays open until a key is pressed)
REM See src/constants.py RC_* for the exit-code definitions.
REM
REM Args are forwarded to python, e.g.:
REM   run_ib_sync.bat --mode auto          (scheduler: pick activity/confirmation)
REM   run_ib_sync.bat --mode confirmation  (manual same-day pull)
REM   run_ib_sync.bat --no-delay --mode confirmation  (debug: skip the boot wait)

setlocal
cd /d "%~dp0\.."

REM Forward all args to python; consume a leading --no-delay (skips the boot wait).
set "PYARGS=%*"

REM 30-second WiFi delay (FR-ENTRY-2): wait for network to come up after boot.
if /i "%~1"=="--no-delay" (
    set "PYARGS=%PYARGS:*--no-delay=%"
    goto :run
)
timeout /t 30 /nobreak >nul

:run
REM Logging goes to logs\ib_sync_YYYYMMDD.log (written by Python, see _setup_logging)
REM plus the console. No shell redirect needed.
call "venv\Scripts\activate.bat"
python -m src.ib_sync %PYARGS%
set RC=%ERRORLEVEL%

REM HARD failure (token expired / auth / unexpected): keep this window open until a
REM key is pressed, so an unattended scheduled run cannot fail silently. Exit code
REM is unchanged. Only RC=3 pauses; 0 and 2 close automatically as before.
if "%RC%"=="3" (
    echo.
    echo ============================================================
    echo  TraderLens: sync FAILED ^(exit code 3^) - needs your action.
    echo  Most likely the IBKR Flex token expired / is invalid / IP-restricted.
    echo  Fix: IBKR Client Portal -^> Settings -^> Flex Web Service, regenerate
    echo       the token, then update IBKR_FLEX_TOKEN and
    echo       IBKR_FLEX_TOKEN_EXPIRES in .env. See logs\ for details.
    echo ============================================================
    pause
)
endlocal & exit /b %RC%
