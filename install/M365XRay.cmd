@echo off
rem M365 X-Ray - installer and setup menu.
rem Double-click this file. It opens the setup menu in PowerShell.
title M365 X-Ray - Setup
rem Started from a PowerShell 7 window, Windows PowerShell would inherit modules it can't load.
set "PSModulePath="
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install\M365XRay.ps1" %*
if errorlevel 1 pause
