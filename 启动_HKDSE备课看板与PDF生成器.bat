@echo off
setlocal
chcp 65001 >nul
title HKDSE Maths Dashboard - PDF Generator
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if exist "%LOCALAPPDATA%\hermes\bin\uv.exe" set "PATH=%LOCALAPPDATA%\hermes\bin;%PATH%"

echo Starting HKDSE Maths Dashboard and PDF Engine...
echo (Please wait 2-5 seconds; your browser will open automatically)
echo.

set "PYCODE=import pathlib, runpy, sys; p = next(pathlib.Path('.').glob('HKDSE_PDF_*.py')).resolve(); sys.argv = [str(p)] + sys.argv[1:]; runpy.run_path(str(p), run_name='__main__')"

where uv >nul 2>nul
if not errorlevel 1 (
    uv run --with pymupdf python -c "%PYCODE%" %*
    goto :after_run
)

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "%PYCODE%" %*
    goto :after_run
)

where python >nul 2>nul
if not errorlevel 1 (
    python -c "%PYCODE%" %*
    goto :after_run
)

echo [ERROR] Please install uv (https://docs.astral.sh/uv/) or Python 3 with pymupdf.
pause
exit /b 1

:after_run
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to start PDF engine. If using Python without uv, run: pip install -r requirements-local.txt
    pause
)
