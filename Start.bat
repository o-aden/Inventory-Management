@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || goto missing_folder

set "PYTHONHOME="
set "PYTHONPATH="
set "PY_PYTHON3="
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYLAUNCHER_ALWAYS_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "VENV_PYTHON=.venv\Scripts\python.exe"
set "CHECK_RUNTIME=import sqlite3, sys; compatible = sys.version_info[:2] >= (3, 10) and sqlite3.sqlite_version_info >= (3, 37, 0)"

:menu
echo.
echo Inventory Management and Tracking
echo   1. Launch Demonstration
echo   2. Launch Normal Inventory
echo   3. Reset Demonstration Data
echo   4. Exit
choice /c 1234 /n /m "Select an option: "
if errorlevel 255 goto menu_failed
if errorlevel 4 goto done
if errorlevel 3 goto reset
if errorlevel 2 goto inventory
if not errorlevel 1 goto done
set "MODE=demo"
goto prepare

:inventory
set "MODE=inventory"
goto prepare

:reset
set "MODE=reset"

:prepare
if not exist "%VENV_PYTHON%" goto find_python
"%VENV_PYTHON%" -c "%CHECK_RUNTIME%; sys.exit(not compatible or sys.prefix == sys.base_prefix)" >nul 2>&1
if not errorlevel 1 goto run

:find_python
for %%P in ("py -3.12" "python3.12.exe" "python") do (
    %%~P -c "%CHECK_RUNTIME%; sys.exit(not compatible or sys.version_info[:2] != (3, 12))" >nul 2>&1
    if not errorlevel 1 (
        set "BASE_PYTHON=%%~P"
        goto setup
    )
)
for %%P in ("py -3" "python" "py -3.11" "py -3.10") do (
    %%~P -c "%CHECK_RUNTIME%; sys.exit(not compatible)" >nul 2>&1
    if not errorlevel 1 (
        set "BASE_PYTHON=%%~P"
        goto setup
    )
)
echo No compatible Python interpreter was found.
echo This project needs Python 3.10 or newer with SQLite 3.37.0 or newer for STRICT tables.
echo Install Python 3.12 from https://www.python.org/downloads/windows/ and reopen Start.bat.
goto menu

:setup
echo Creating the project virtual environment...
%BASE_PYTHON% --version
%BASE_PYTHON% -m venv .venv
if errorlevel 1 goto venv_failed

:run
"%VENV_PYTHON%" -u -m scripts.launcher "%MODE%"
goto menu

:venv_failed
echo Could not create the .venv folder. Check that the project is extracted to a writable folder.
echo If .venv came from another location, rename it and try again.
goto menu

:done
popd
exit /b 0

:menu_failed
echo Could not read a menu choice. Open Start.bat in a Windows Command Prompt.
popd
exit /b 1

:missing_folder
echo Could not open the project folder. Extract the entire repository before running Start.bat.
pause
exit /b 1
