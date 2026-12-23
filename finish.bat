@echo off
REM FleetMind: works through FINISH_PLAN.md until it is done or 25 December 18:00 Riga time. See scripts\finish_loop.py.
REM To stop it: create a file named STOP_FINISH in this folder. "finish.bat test" does one short test run.
title FleetMind finish plan
set "PATH=%USERPROFILE%\.local\bin;%APPDATA%\npm;%ProgramFiles%\nodejs;%PATH%"
cd /d "%~dp0"
if not exist nightly_logs mkdir nightly_logs
set ANTHROPIC_API_KEY=
".venv\Scripts\python.exe" "scripts\finish_loop.py" %*
