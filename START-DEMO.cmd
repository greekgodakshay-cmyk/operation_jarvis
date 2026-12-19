@echo off
title Operation JARVIS - Demo Launcher
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0START-DEMO.ps1"
if errorlevel 1 (
    echo.
    echo [ERROR] Startup encountered a problem. Review the output above.
    pause
)
