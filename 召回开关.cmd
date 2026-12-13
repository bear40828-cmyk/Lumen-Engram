@echo off
setlocal
python.exe -B "%~dp0recall_switch.py" panel
if errorlevel 1 pause
