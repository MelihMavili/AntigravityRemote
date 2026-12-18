@echo off
setlocal EnableExtensions

REM Detect the directory where install.bat is located (strip trailing backslash)
set "PROJECT_DIR=%~dp0"
if "%PROJECT_DIR:~-1%"=="\" set "PROJECT_DIR=%PROJECT_DIR:~0,-1%"

echo ========================================================
echo   Antigravity Remote - One-Click Windows Installer
echo ========================================================
echo [INFO] Install directory: %PROJECT_DIR%
echo.

REM 1. Check Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found in PATH.
    echo [ERROR] Install Python 3.11+ from https://www.python.org/downloads/
    echo [ERROR] Make sure to check "Add python.exe to PATH" during setup.
    pause
    exit /b 1
)
for /f "delims=" %%V in ('python --version 2^>^&1') do echo [OK] Found %%V

REM 2. Create virtual environment if missing
if not exist "%PROJECT_DIR%\.venv\Scripts\python.exe" (
    echo.
    echo [1/5] Creating isolated Python virtual environment (.venv)...
    python -m venv "%PROJECT_DIR%\.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv.
        pause
        exit /b 1
    )
) else (
    echo [1/5] Virtual environment (.venv) already exists.
)

set "VENV_PY=%PROJECT_DIR%\.venv\Scripts\python.exe"

REM 3. Install pinned runtime dependencies and pip-audit
echo.
echo [2/5] Installing pinned dependencies and pip-audit...
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%PROJECT_DIR%\requirements.txt"
if errorlevel 1 (
    echo [ERROR] Failed to install requirements.txt.
    pause
    exit /b 1
)
"%VENV_PY%" -m pip install --disable-pip-version-check pip-audit
if errorlevel 1 (
    echo [ERROR] Failed to install pip-audit.
    pause
    exit /b 1
)

REM 4. Generate personalized local .bat launchers from templates
echo.
echo [3/5] Generating local launcher scripts...
powershell -NoProfile -Command "$dir = $env:PROJECT_DIR; foreach ($pair in @(@('Antigravity_Remote_Baslat.example.bat','Antigravity_Remote_Baslat.bat'), @('Antigravity_Remote_Durdur.example.bat','Antigravity_Remote_Durdur.bat'))) { $src = Join-Path $dir $pair[0]; $dst = Join-Path $dir $pair[1]; if (-not (Test-Path $src)) { Write-Error ('Missing template: ' + $src); exit 1 }; $content = [System.IO.File]::ReadAllText($src).Replace('YOUR_PROJECT_DIR_HERE', $dir); [System.IO.File]::WriteAllText($dst, $content, [System.Text.Encoding]::ASCII) }"
if errorlevel 1 (
    echo [ERROR] Failed to generate local .bat launcher files.
    pause
    exit /b 1
)
echo [OK] Created Antigravity_Remote_Baslat.bat and Antigravity_Remote_Durdur.bat

echo.
choice /C YN /N /M "Copy launchers to your Desktop for one-click access? (Y/N): "
if errorlevel 2 goto skip_desktop
powershell -NoProfile -Command "$desktop = [Environment]::GetFolderPath('Desktop'); Copy-Item -Path (Join-Path $env:PROJECT_DIR 'Antigravity_Remote_Baslat.bat'), (Join-Path $env:PROJECT_DIR 'Antigravity_Remote_Durdur.bat') -Destination $desktop -Force; Write-Output ('[OK] Copied launchers to Desktop: ' + $desktop)"
:skip_desktop

REM 5. Configure Tailscale serve if Tailscale is installed
echo.
echo [4/5] Checking Tailscale...
set "TS_EXE="
where tailscale >nul 2>&1
if %errorlevel% equ 0 (
    set "TS_EXE=tailscale"
) else if exist "C:\Program Files\Tailscale\tailscale.exe" (
    set "TS_EXE=C:\Program Files\Tailscale\tailscale.exe"
)

if defined TS_EXE (
    echo [INFO] Enabling private Tailscale Serve for http://127.0.0.1:8765...
    "%TS_EXE%" serve --bg http://127.0.0.1:8765
    echo.
    "%TS_EXE%" serve status
) else (
    echo [WARN] Tailscale CLI was not found on this machine.
    echo [WARN] To access the panel privately from your phone:
    echo        1. Install Tailscale on Windows and your phone: https://tailscale.com/download/windows
    echo        2. Sign in with the same account on both devices.
    echo        3. Enable MagicDNS and HTTPS Certificates in Tailscale Admin Console.
    echo        4. Run: tailscale serve --bg http://127.0.0.1:8765
)

REM 6. Run preflight security check
echo.
echo [5/5] Running preflight security check...
"%VENV_PY%" "%PROJECT_DIR%\preflight.py"

echo.
echo ========================================================
echo   Installation Complete!
echo ========================================================
echo Next steps:
echo   1. Close Antigravity IDE if it is currently open.
echo   2. Double-click Antigravity_Remote_Baslat.bat.
echo   3. Open your private https://^<device^>.^<tailnet^>.ts.net/ URL on your phone.
echo   4. (Optional) Verify DOM selectors with:
echo      .venv\Scripts\python.exe inspect_cdp.py
echo.
pause
exit /b 0
