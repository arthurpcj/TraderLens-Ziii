<#
.SYNOPSIS
  Register the TraderLens daily auto-run as a Windows Scheduled Task.

.DESCRIPTION
  Auto-runs the Activity-Flex pipeline (`pythonw -m src.ib_sync --mode auto
  --wait-network`: NO console window; normal runs show nothing). This covers the VERIFIED Activity path (T+1: fetches
  up to "yesterday" ET — stable settled data; see Step 8). The same-day Trade
  Confirmation evening run is NOT included yet (blocked on spike-002 C2).

  ⚠ RATE-LIMIT SAFETY (ADR-002 — permanent IP-ban risk). This task is the
  scheduling layer, so its frequency matters:
    - Few triggers/day only (logon + one daily time). NOT polling.
    - NO auto-retry on failure (RestartCount 0) — a failed run waits for the
      next natural trigger. Auto-retry loops can hammer Flex -> ban.
    - MultipleInstances=IgnoreNew — never run two copies at once (avoids two
      Flex calls racing the 10-min gate).
    - ExecutionTimeLimit=12h: only when something needs you (HARD failure, token
      expiring, no recent success) a dialog is shown, at most once per kind per
      day, and the run waits for you to click OK; a short limit would kill the
      dialog before you see it. While one waits, later triggers are skipped
      (IgnoreNew) - harmless.
    - The real safety net is the Python gate (state.last_flex_call_ts): even if
      a trigger fires "too soon", ib_sync skips the Flex call. Extra triggers
      are harmless & idempotent by design.

  Idempotent: re-running this script replaces the existing task, and removes the
  legacy pre-rename 'TradeLens IB Sync' task (.bat, shows a window) if present.
  Does NOT execute the pipeline now — it only registers; first run is at the
  next logon / daily time.

.NOTES
  Run from an elevated-or-normal PowerShell (registers under the current user):
    powershell -ExecutionPolicy Bypass -File scripts\register_ib_sync_task.ps1
  Remove with:
    Unregister-ScheduledTask -TaskName 'TraderLens IB Sync' -Confirm:$false
#>

# --- self-elevate: registering a scheduled task needs an elevated shell ------
# (VS Code's integrated terminal is NOT elevated -> Register fails 0x80070005.)
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "Not elevated -> relaunching as administrator (approve the UAC prompt)." -ForegroundColor Yellow
    Write-Host "A new elevated PowerShell window will open, do the work, and stay open." -ForegroundColor Yellow
    try {
        Start-Process powershell.exe -Verb RunAs -ArgumentList @(
            '-NoExit', '-ExecutionPolicy', 'Bypass', '-NoProfile',
            '-File', "`"$($MyInvocation.MyCommand.Path)`""
        ) -ErrorAction Stop
    } catch {
        Write-Host "[FAILED] Elevation cancelled/blocked: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host "Fallback: open an admin PowerShell manually and re-run this script." -ForegroundColor Yellow
        exit 1
    }
    exit 0
}

# --- config -----------------------------------------------------------------
$TaskName  = 'TraderLens IB Sync'
# ONE task drives both Flex queries via `--mode auto`; the Python picks mode by
# real NY time + state (so DST drift is harmless): past NY close & today's
# Confirmation not yet captured -> Confirmation (same-day, primary feed);
# at the Activity slot (NY >=20) & Confirmation already in -> Activity (T+1
# backup/reconcile); otherwise -> skip (no Flex call).
#
# Daily fires are anchored to NY time and converted to THIS machine's local
# time, so the task works wherever the PC is (Beijing, California, London...).
# Each NY slot is converted at a winter and a summer date and the results are
# merged, so both DST regimes are covered without re-registering:
#   NY 16:00  Confirmation slot (post-close)
#   NY 20:00  Activity slot (T+1 availability ~20:10; Python skips until ready)
#   NY 21:00  Activity retry
# On a UTC+8 machine this yields 04:00 / 05:00 / 08:00 / 09:00 / 10:00, the
# same five fires as before. On US Pacific it yields 13:00 / 17:00 / 18:00.
# Python's 10-min gate still caps ACTUAL Flex calls at <=2/day (ADR-002 safe).
$NySlots = @('16:00', '20:00', '21:00')
$NyZone  = [System.TimeZoneInfo]::FindSystemTimeZoneById('Eastern Standard Time')
$Year    = (Get-Date).Year
$Inv     = [System.Globalization.CultureInfo]::InvariantCulture
$TriggerTimes = @(
    foreach ($probe in @("$Year-01-15", "$Year-07-15")) {
        foreach ($slot in $NySlots) {
            $ny  = [datetime]::ParseExact("$probe $slot", 'yyyy-MM-dd HH:mm', $Inv)
            $utc = [System.TimeZoneInfo]::ConvertTimeToUtc($ny, $NyZone)
            [System.TimeZoneInfo]::ConvertTimeFromUtc($utc, [System.TimeZoneInfo]::Local).ToString('HH:mm')
        }
    }
) | Sort-Object -Unique

# --- resolve paths from this script's location -------------------------------
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root      = Split-Path -Parent $ScriptDir
# pythonw.exe = Python without a console window (windowless scheduled runs).
$Pyw       = Join-Path $Root 'venv\Scripts\pythonw.exe'

if (-not (Test-Path $Pyw)) {
    Write-Error "Not found: $Pyw  (create the venv first, see README)"
    exit 1
}
Write-Host "Project root : $Root"
Write-Host "Interpreter  : $Pyw  (no console window)"
Write-Host "Daily fires  : $($TriggerTimes -join ', ') (this PC's local time) + at logon  [--mode auto]"

# --- action: run python directly, windowless, in auto mode. --wait-network polls
# DNS (<=30 s) instead of the .bat's fixed 30 s sleep. Anything needing the user is
# shown as a dialog by Python itself (src/notify.py).
$action = New-ScheduledTaskAction -Execute $Pyw -Argument '-m src.ib_sync --mode auto --wait-network' -WorkingDirectory $Root

# --- triggers: at logon + N explicit daily times (no mid-zone wasted spawns) -
$tLogon = New-ScheduledTaskTrigger -AtLogOn
$tDailies = $TriggerTimes | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }

# --- settings: run-if-missed, battery-OK, NO auto-retry, single instance -----
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 12) `
    -RestartCount 0

# --- principal: only when this user is logged on (keeps venv + user env) -----
$principal = New-ScheduledTaskPrincipal `
    -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) `
    -LogonType Interactive `
    -RunLevel Limited

# --- remove the legacy pre-rename task ----------------------------------------
# Before the TradeLens -> TraderLens rename the task was called 'TradeLens IB Sync'
# and ran the console .bat (window + 30 s wait). If it is left behind it fires on
# the same triggers -> a visible window and a duplicate daily run. Only remove it
# when it really is ours (its action points at run_ib_sync.bat), never a
# same-named unrelated task.
$LegacyTaskName = 'TradeLens IB Sync'
$legacy = Get-ScheduledTask -TaskName $LegacyTaskName -ErrorAction SilentlyContinue
if ($legacy) {
    $legacyExe = [string]$legacy.Actions[0].Execute
    if ($legacyExe -like '*run_ib_sync.bat') {
        Write-Host "Legacy task '$LegacyTaskName' found -> removing." -ForegroundColor Yellow
        Unregister-ScheduledTask -TaskName $LegacyTaskName -Confirm:$false
    } else {
        Write-Host "Task '$LegacyTaskName' exists but is not ours (action: $legacyExe) -> left alone." -ForegroundColor Yellow
    }
}

# --- (re)register -------------------------------------------------------------
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Write-Host "Existing task found -> replacing." -ForegroundColor Yellow
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

try {
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger (@($tLogon) + $tDailies) `
        -Settings $settings `
        -Principal $principal `
        -Description 'TraderLens IBKR Flex sync (--mode auto): same-day Trade Confirmation (primary) + T+1 Activity (backup/reconcile). Rate-limit-safe: Python gate caps Flex calls at <=2/day; no auto-retry.' `
        -ErrorAction Stop | Out-Null
} catch {
    Write-Host "`n[FAILED] Could not register task: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Most likely cause: this needs an ELEVATED shell." -ForegroundColor Yellow
    Write-Host "Fix: right-click PowerShell -> 'Run as administrator', then run:"
    Write-Host "  powershell -ExecutionPolicy Bypass -File `"$($MyInvocation.MyCommand.Path)`""
    exit 1
}

# Verify it actually exists (Register can emit a non-terminating error and still
# look like it 'ran' — confirm before claiming success).
if (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) {
    Write-Host "`n[FAILED] Task not found after registration (likely access denied)." -ForegroundColor Red
    Write-Host "Re-run in an ADMIN PowerShell (right-click -> Run as administrator)." -ForegroundColor Yellow
    exit 1
}

Write-Host "`nRegistered '$TaskName'." -ForegroundColor Green
Write-Host "Triggers: at logon + daily $($TriggerTimes -join ' / ') (this PC's local time)  [--mode auto]."
Write-Host "First run: next logon or next trigger time — NOT now (no Flex call on registration)."
Write-Host "`nInspect : Get-ScheduledTask -TaskName '$TaskName' | Get-ScheduledTaskInfo"
Write-Host "Run once: Start-ScheduledTask -TaskName '$TaskName'   (respects the 10-min gate)"
Write-Host "Remove  : Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
