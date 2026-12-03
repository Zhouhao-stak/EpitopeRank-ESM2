@echo off
cd /d "%~dp0..\.."
REM EpitopeRank ESM-2 Windowed Desktop Build Script - Outputs to dist/
REM Usage:
REM   scripts\windows\build.bat            (default: fast-start --onedir portable folder)
REM   scripts\windows\build.bat --onefile  (optional: single-file EXE)

setlocal enabledelayedexpansion

set "BUILD_MODE=onedir"
set "SPEC_FILE=packaging\EpitopeRank-Desktop-Onedir.spec"
set "WORK_DIR=packaging\build-temp-onedir"
set "TARGET_EXE=dist\EpitopeRank-Desktop-ESM2-portable\EpitopeRank-Desktop-ESM2.exe"

if /I "%~1"=="--onefile" (
    set "BUILD_MODE=onefile"
    set "SPEC_FILE=packaging\EpitopeRank-Desktop-OneFile.spec"
    set "WORK_DIR=packaging\build-temp"
    set "TARGET_EXE=dist\EpitopeRank-Desktop-ESM2.exe"
)

echo ========================================
echo   EpitopeRank ESM-2 Desktop Build (%BUILD_MODE%)
echo ========================================
echo.

set "PY_EXE="
if exist "packaging\build-env\Scripts\pyinstaller.exe" set "PY_EXE=packaging\build-env\Scripts\python.exe"
if not defined PY_EXE if exist ".venv\Scripts\pyinstaller.exe" set "PY_EXE=.venv\Scripts\python.exe"
if not defined PY_EXE if exist "venv\Scripts\pyinstaller.exe" set "PY_EXE=venv\Scripts\python.exe"
if not defined PY_EXE if exist "..\SpliceGAIP\venv\Scripts\pyinstaller.exe" set "PY_EXE=..\SpliceGAIP\venv\Scripts\python.exe"
if not defined PY_EXE (
    echo ERROR: Virtual environment with PyInstaller and pywebview not found!
    exit /b 1
)

echo [1/4] Cleaning previous builds...
if exist "%WORK_DIR%" rmdir /s /q "%WORK_DIR%"
for /d /r "epitoperank" %%D in (__pycache__) do @if exist "%%D" rmdir /s /q "%%D"
if exist "__pycache__" rmdir /s /q "__pycache__"
echo       Done.
echo.

echo [2/4] Building windowed EXE with PyInstaller (%PY_EXE%)...
"%PY_EXE%" -m PyInstaller "%SPEC_FILE%" ^
    --distpath dist ^
    --workpath "%WORK_DIR%" ^
    --noconfirm
if errorlevel 1 (
    echo.
    echo ERROR: Build failed!
    exit /b 1
)
echo       Done.
echo.

echo [3/4] Copying sanitized configuration templates and notices (never copying .env secrets)...
if exist ".env.example" (
    copy /Y ".env.example" "dist\.env.example" >nul 2>&1
    if /I "%BUILD_MODE%"=="onedir" if exist "dist\EpitopeRank-Desktop-ESM2-portable" (
        copy /Y ".env.example" "dist\EpitopeRank-Desktop-ESM2-portable\.env.example" >nul 2>&1
    )
)
if exist "THIRD_PARTY_NOTICES.md" (
    copy /Y "THIRD_PARTY_NOTICES.md" "dist\THIRD_PARTY_NOTICES.md" >nul 2>&1
    if /I "%BUILD_MODE%"=="onedir" if exist "dist\EpitopeRank-Desktop-ESM2-portable" (
        copy /Y "THIRD_PARTY_NOTICES.md" "dist\EpitopeRank-Desktop-ESM2-portable\THIRD_PARTY_NOTICES.md" >nul 2>&1
    )
)
echo       Copied .env.example and THIRD_PARTY_NOTICES.md (real .env is intentionally excluded).
echo       Done.
echo.

echo [4/4] Verifying output...
if exist "%TARGET_EXE%" (
    for %%I in ("%TARGET_EXE%") do set SIZE=%%~zI
    set /a SIZE_MB=!SIZE! / 1048576
    echo       SUCCESS!
    echo ========================================
    echo   Mode:     %BUILD_MODE%
    echo   Location: %TARGET_EXE%
    echo   EXE Size: !SIZE_MB! MB
    echo ========================================
) else (
    echo ERROR: %TARGET_EXE% not found!
    exit /b 1
)
