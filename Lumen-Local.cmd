@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "CLI=C:\Program Files\WindowsApps\OpenAI.Codex_26.1209.5187.0_x64__2p2nqsd0c76g0\app\resources\codex.exe"
if exist "%CLI%" goto ready
for /f "delims=" %%I in ('powershell.exe -NoProfile -Command "(Get-AppxPackage OpenAI.Codex).InstallLocation"') do set "CLI=%%I\app\resources\codex.exe"
if exist "%CLI%" goto ready
echo Codex desktop executable not found. Update the launcher path.
pause
exit /b 1
:ready
if /i "%~1"=="--check" (
  "%CLI%" --version
  exit /b
)
"%CLI%" -C "%CD%"
if errorlevel 1 pause
