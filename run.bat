@echo off
rem Starts LagLock. It asks for administrator rights (needed for firewall rules and speed limits).
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python 3.9+ is required: https://www.python.org/downloads/
    pause
    exit /b 1
)

python -c "import pydivert, psutil, obsws_python" >nul 2>nul
if errorlevel 1 (
    echo Installing requirements...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        pause
        exit /b 1
    )
)

start "" pythonw -m laglock %*
