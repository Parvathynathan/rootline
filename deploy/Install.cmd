@echo off
title Rootline installer
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0rootline.ps1" install %*
echo.
pause
