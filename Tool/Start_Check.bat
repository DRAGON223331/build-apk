@echo off
chcp 65001 > nul
title Gawhara Cookies Suite v9.0 - Launcher
mode con: cols=102 lines=40
cd /d "%~dp0"

set "PY_CMD="

where python > nul 2>&1
if %errorlevel% equ 0 (
    set "PY_CMD=python"
    goto :CHECK_LIBS
)

where py > nul 2>&1
if %errorlevel% equ 0 (
    set "PY_CMD=py"
    goto :CHECK_LIBS
)

for %%V in (Python313 Python312 Python311 Python310) do (
    if exist "%LocalAppData%\Programs\Python\%%V\python.exe" (
        set "PY_CMD=%LocalAppData%\Programs\Python\%%V\python.exe"
        goto :CHECK_LIBS
    )
    if exist "C:\Program Files\%%V\python.exe" (
        set "PY_CMD=C:\Program Files\%%V\python.exe"
        goto :CHECK_LIBS
    )
)

echo [!] Python was not found automatically. Please install Python 3.10+ and add it to PATH.
pause
exit /b 1

:CHECK_LIBS
"%PY_CMD%" -c "import requests, selenium" > nul 2>&1
if %errorlevel% equ 0 goto :RUN_APP

echo [Gawhara Cookies v9.0] Installing required packages (requests, selenium)...
"%PY_CMD%" -m pip install --upgrade pip > nul 2>&1
"%PY_CMD%" -m pip install --prefer-binary requests selenium

"%PY_CMD%" -c "import requests, selenium" > nul 2>&1
if %errorlevel% neq 0 (
    echo [!] Retrying via fallback mirror...
    "%PY_CMD%" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn --prefer-binary requests selenium
)

:RUN_APP
cls
"%PY_CMD%" checker.py %*
echo.
echo [Gawhara Cookies v9.0] Execution finished.
pause