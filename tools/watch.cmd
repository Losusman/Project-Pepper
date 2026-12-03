@echo off
REM Live corpus-run watcher. Double-click, or: tools\watch.cmd
REM Prints one status line and stops when the run is over.
REM   tools\watch.cmd          every 45 seconds (the default)
REM   tools\watch.cmd 600      every 10 minutes, for a long multi-entity run
title Pepper run watcher
cd /d "%~dp0.."
set EVERY=%1
if "%EVERY%"=="" set EVERY=45
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\watch_loop.ps1" -Console -Every %EVERY%
