@echo off
rem Builds dist\LagLock.exe (one file, asks for admin when started).
cd /d "%~dp0"
python -m pip install -r requirements.txt pyinstaller || exit /b 1
python -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
    --name LagLock ^
    --icon laglock\assets\laglock.ico ^
    --add-data "laglock\assets;laglock\assets" ^
    --add-data "LICENSE;." --add-data "NOTICE;." ^
    --collect-all pydivert --exclude-module numpy --exclude-module PIL ^
    --version-file version_info.txt ^
    LagLock.pyw || exit /b 1
echo.
echo Built dist\LagLock.exe
