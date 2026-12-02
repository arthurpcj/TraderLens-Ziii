@echo off
REM TraderLens status: double-click to see recent runs, sync position, token expiry
REM and the next scheduled run. Read-only: no Flex call, no network.
REM Extra args are forwarded, e.g.:  status.bat --days 7
setlocal
cd /d "%~dp0\.."
"venv\Scripts\python.exe" -m src.status %*
echo.
pause
endlocal
