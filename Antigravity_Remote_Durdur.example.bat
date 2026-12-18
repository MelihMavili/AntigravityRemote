@echo off
setlocal EnableExtensions

REM ========================================================================
REM  SETUP: Copy this file to Antigravity_Remote_Durdur.bat and replace
REM  YOUR_PROJECT_DIR_HERE below with the full path to your project folder.
REM  Example: C:\Users\YourName\Projects\AntigravityRemote
REM ========================================================================
set "PROJECT_DIR=YOUR_PROJECT_DIR_HERE"

if /I "%PROJECT_DIR%"=="YOUR_PROJECT_DIR_HERE" (
    echo [ERROR] Please edit this file and replace YOUR_PROJECT_DIR_HERE
    echo [ERROR] with the full path to your AntigravityRemote folder.
    pause
    exit /b 1
)

set "PID_FILE=%PROJECT_DIR%\logs\server.pid"

echo ========================================================
echo   Antigravity Remote - Stop Background Server
echo ========================================================

powershell -NoProfile -Command "$stopped = @(); $procs = Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object { $_.CommandLine -like '*AntigravityRemote*server.py*' }; foreach ($p in $procs) { try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; $stopped += $p.ProcessId } catch {} }; if ($stopped.Count -gt 0) { Write-Output ('[OK] Stopped Antigravity Remote server PID(s): ' + ($stopped -join ', ')) } else { Write-Output '[INFO] Antigravity Remote server is not currently running.' }"

if exist "%PID_FILE%" del /f /q "%PID_FILE%" >nul 2>&1

echo.
timeout /t 2 /nobreak >nul
exit /b 0
