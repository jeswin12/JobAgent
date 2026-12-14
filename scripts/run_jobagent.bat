@echo off
title JobAgent - keep this window open (minimise it)
cd /d "C:\Users\jeswi\JobAgent"
:loop
"C:\Users\jeswi\JobAgent\.venv\Scripts\python.exe" -m jobagent
echo.
echo JobAgent stopped. Restarting in 60 seconds. Close this window to stop it for good.
timeout /t 60 /nobreak >nul
goto loop
