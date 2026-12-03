@echo off
REM Build a single-file Windows executable.
REM Requires: pip install pyinstaller

setlocal
cd /d %~dp0

echo [1/3] cleaning old build artifacts
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo [2/3] running tests
set PYTHONPATH=src
python -m unittest discover -s tests
if errorlevel 1 (
    echo tests failed, aborting
    exit /b 1
)

echo [3/3] building
pyinstaller --clean --noconfirm peektable.spec
if errorlevel 1 (
    echo build failed
    exit /b 1
)

for %%f in (dist\peektable.exe) do echo built: %%~zf bytes
endlocal
