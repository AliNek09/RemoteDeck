@echo off
cd /d "%~dp0"
python.exe deck ui
if errorlevel 1 pause
