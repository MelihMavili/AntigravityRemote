@echo off
setlocal EnableExtensions

REM ========================================================================
REM  SETUP: Copy this file to Antigravity_Remote_Baslat.bat and replace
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

set "VENV_PY=%PROJECT_DIR%\.venv\Scripts\python.exe"
set "VENV_PYW=%PROJECT_DIR%\.venv\Scripts\pythonw.exe"
set "SERVER_PY=%PROJECT_DIR%\server.py"
set "PREFLIGHT_PY=%PROJECT_DIR%\preflight.py"
set "LOG_DIR=%PROJECT_DIR%\logs"
set "PID_FILE=%LOG_DIR%\server.pid"
set "IDE_EXE=%LOCALAPPDATA%\Programs\Antigravity IDE\Antigravity IDE.exe"

echo ========================================================
echo   Antigravity Remote - Secure Local Launcher
echo ========================================================

if not exist "%VENV_PY%" (
    echo [ERROR] Virtual environment not found: %VENV_PY%
    pause
    exit /b 1
)

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

REM 1. Prevent duplicate background instances
powershell -NoProfile -Command "$procs = Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object { $_.CommandLine -like '*AntigravityRemote*server.py*' }; if ($procs) { Write-Output ('RUNNING:' + ($procs.ProcessId -join ',')); exit 10 } else { exit 0 }"
if %errorlevel% equ 10 (
    echo [INFO] Antigravity Remote server is already running in the background.
    echo [INFO] URL: http://127.0.0.1:8765
    pause
    exit /b 0
)

REM 2. Ensure tailscale serve forwarding is active (idempotent)
set "TS_EXE="
where tailscale >nul 2>&1
if %errorlevel% equ 0 (
    set "TS_EXE=tailscale"
) else if exist "C:\Program Files\Tailscale\tailscale.exe" (
    set "TS_EXE=C:\Program Files\Tailscale\tailscale.exe"
)
if defined TS_EXE (
    "%TS_EXE%" serve status 2>nul | findstr /C:"127.0.0.1:8765" >nul
    if errorlevel 1 (
        echo [INFO] Enabling tailscale serve for http://127.0.0.1:8765...
        "%TS_EXE%" serve --bg http://127.0.0.1:8765 >nul 2>&1
    )
)

REM 3. Run preflight security & health check
echo.
"%VENV_PY%" "%PREFLIGHT_PY%"
if errorlevel 1 (
    echo.
    echo [ERROR] Preflight security check failed. Startup aborted.
    pause
    exit /b 1
)

REM 4. Check Antigravity IDE CDP debugging port state
echo.
powershell -NoProfile -Command "$ide = Get-CimInstance Win32_Process -Filter \"Name='Antigravity IDE.exe'\"; if (-not $ide) { exit 20 }; $withCdp = $ide | Where-Object { $_.CommandLine -like '*--remote-debugging-port=9222*' }; if ($withCdp) { exit 21 } else { exit 22 }"
set "IDE_STATE=%errorlevel%"

if "%IDE_STATE%"=="21" (
    echo [OK] Antigravity IDE is already running with --remote-debugging-port=9222.
) else if "%IDE_STATE%"=="22" (
    echo [WARN] Antigravity IDE is already running WITHOUT --remote-debugging-port=9222.
    echo [WARN] Live transcript monitoring will work, but sending prompts via CDP will be blocked
    echo [WARN] until you close Antigravity IDE and relaunch it with this script.
) else if "%IDE_STATE%"=="20" (
    if exist "%IDE_EXE%" (
        echo [INFO] Launching Antigravity IDE with strict localhost CDP on 127.0.0.1:9222...
        start "" "%IDE_EXE%" --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1
    ) else (
        echo [WARN] Antigravity IDE executable not found at: %IDE_EXE%
    )
)

REM 5. Start local web server windowless using pythonw.exe
echo.
echo [INFO] Starting Antigravity Remote server in background (127.0.0.1:8765)...
powershell -NoProfile -Command "Start-Process -FilePath '%VENV_PYW%' -ArgumentList '\"%SERVER_PY%\"' -WorkingDirectory '%PROJECT_DIR%' -WindowStyle Hidden"

timeout /t 2 /nobreak >nul

powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8765/api/status' -UseBasicParsing -TimeoutSec 3; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }"
if errorlevel 1 (
    echo [WARN] Server did not respond yet on http://127.0.0.1:8765.
    echo [WARN] Check log file: %LOG_DIR%\app.log
    pause
    exit /b 1
)

echo [OK] Antigravity Remote is running!
echo [OK] Local URL: http://127.0.0.1:8765
echo [OK] Log file:  %LOG_DIR%\app.log
echo.
timeout /t 3 /nobreak >nul
exit /b 0
