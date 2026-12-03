@echo off
REM Advanced live watcher for a corpus run.
REM
REM   tools\watch_live.cmd            redraw every 30s until the run ends
REM   tools\watch_live.cmd 15         redraw every 15s
REM
REM Also writes output\LIVE.txt (current panel, overwritten) and
REM output\LIVE_history.txt (every panel, appended) so the run can be read back
REM afterwards - the live view is gone the moment it redraws.
setlocal
set EVERY=%1
if "%EVERY%"=="" set EVERY=30
cd /d "%~dp0.."
py tools\watch_live.py --every %EVERY% --out output\LIVE.txt --history output\LIVE_history.txt
endlocal
