# Registers JobAgent to start automatically when you log in to Windows, and restart if it stops.
#
# Run once, from the JobAgent folder, in a normal PowerShell window:
#   powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
# To remove it later:
#   Unregister-ScheduledTask -TaskName JobAgent -Confirm:$false

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

# 1. Use the python.exe inside the project's .venv (Python 3.12, made in Milestone 0)
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Could not find $python. Create the venv first (SETUP.md, Milestone 0)."
}
Write-Host "Using $python"

# 2. Write the launcher: runs JobAgent and restarts it 60 s after any crash
$bat = Join-Path $root "scripts\run_jobagent.bat"
$launcher = @"
@echo off
title JobAgent - keep this window open (minimise it)
cd /d "$root"
:loop
"$python" -m jobagent
echo.
echo JobAgent stopped. Restarting in 60 seconds. Close this window to stop it for good.
timeout /t 60 /nobreak >nul
goto loop
"@
Set-Content -Path $bat -Value $launcher -Encoding ASCII
Write-Host "Wrote $bat"

# 3. Register the scheduled task (at log-on, no time limit, runs on battery too)
$action   = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$bat`"" -WorkingDirectory $root
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "JobAgent" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Personal job-hunting agent (finds, filters, scores, drafts; never applies)" -Force | Out-Null

Write-Host ""
Write-Host "Done. JobAgent will start every time you log in."
Write-Host "Start it now without logging out:  Start-ScheduledTask -TaskName JobAgent"
