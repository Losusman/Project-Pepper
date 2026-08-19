@echo off
setlocal

rem  PEPPER GATEWAY - double-click this file.
rem
rem  A .py run from Explorer opens a console, runs, and closes the window the instant
rem  it finishes - so an empty queue and a crash look identical: a flash. This keeps
rem  the window open either way and says which happened.
rem
rem  Arguments pass straight through:
rem      gateway.bat --seconds 60
rem      gateway.bat --dry-run
rem      gateway.bat --material 500

cd /d "%~dp0"
title Pepper Gateway - suspense resolver

rem  Find an interpreter. Tried by RUNNING it, not by `where` - `where` finds the
rem  Windows Store stub, which exists on PATH and does nothing.
set "PY=py"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 goto nopython

echo.
%PY% tools\gateway.py %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" goto ok
echo   ----------------------------------------------------------------
echo   Ended with code %RC%. The message above is the reason.
echo   Nothing was posted after the last "POSTED." line.
echo   ----------------------------------------------------------------
goto done

:ok
echo   ----------------------------------------------------------------
echo   Session finished cleanly.
echo   "Nothing parked" is not an error - it means the books have no open
echo   questions. Run a statement through Pepper first.
echo   ----------------------------------------------------------------
goto done

:nopython
echo.
echo   No working Python found.
echo   Open a terminal where this works:   py --version
echo   then run:                           py tools\gateway.py
set "RC=9009"

:done
echo.
pause
exit /b %RC%
