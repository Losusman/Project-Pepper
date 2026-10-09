@echo off
REM Pepper — start the app against the NEWEST corpus run.
REM
REM   run.cmd                 read-only  (answers cannot post)
REM   run.cmd --writes        answers post to the ledger
REM   run.cmd --live          the production books instead of a test run
REM   run.cmd --run <dir>     a specific run directory
REM
REM The root used to be typed by hand. Point it one directory wrong and the page comes up
REM perfectly, serving books that do not exist, and reports zeros for every company.
setlocal
cd /d "%~dp0.."
start "" http://127.0.0.1:8790
py tools\dashboard.py %*
