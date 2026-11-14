@echo off
cd /d "%~dp0"
py -3.14 "%~dp0launch_windows.py"
if errorlevel 1 pause
