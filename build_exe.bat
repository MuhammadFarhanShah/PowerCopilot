@echo off
REM Build the PowerCopilot as a standalone Windows .exe
REM Uses --onefile for a single distributable file
setlocal

cd /d "%~dp0"

echo Building PowerCopilot...
echo.

REM Activate venv
call .venv\Scripts\activate.bat

REM Build with PyInstaller
REM Build from the single source of truth.
pyinstaller --noconfirm --clean PowerCopilot.spec

if %ERRORLEVEL% == 0 (
    if not exist "dist\PowerCopilot\circuits\13Bus" mkdir "dist\PowerCopilot\circuits\13Bus"
    copy /Y "circuits\13Bus\IEEE13Bus_combined.dss" "dist\PowerCopilot\circuits\13Bus\" >nul
    copy /Y "circuits\13Bus\IEEE13Nodeckt.dss" "dist\PowerCopilot\circuits\13Bus\" >nul
    copy /Y "circuits\13Bus\IEEELineCodes.DSS" "dist\PowerCopilot\circuits\13Bus\" >nul
    copy /Y "circuits\13Bus\IEEE13Node_BusXY.csv" "dist\PowerCopilot\circuits\13Bus\" >nul
    echo.
    echo Build complete: dist\PowerCopilot\PowerCopilot.exe
    echo.
    echo To run: dist\PowerCopilot\PowerCopilot.exe circuits\13Bus\IEEE13Nodeckt.dss
    echo To self-check: dist\PowerCopilot\PowerCopilot.exe --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
) else (
    echo.
    echo Build FAILED. Check errors above.
)

endlocal
