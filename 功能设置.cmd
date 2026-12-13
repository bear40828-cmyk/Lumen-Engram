@echo off
setlocal
pushd "%~dp0" || exit /b 1
python.exe -B settings_panel.py
if errorlevel 1 pause
popd
