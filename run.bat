@echo off
title Bounce Studio
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (
    where python >nul 2>nul && (set "PY=python") || (
        echo Python 3 was not found. Install it from https://www.python.org/downloads/
        echo and tick "Add python.exe to PATH" during setup.
        pause
        exit /b 1
    )
)

%PY% bounce_studio.py %*
if errorlevel 1 (
    echo.
    echo Bounce Studio exited with an error.
    pause
)
