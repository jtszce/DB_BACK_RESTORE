@echo off
setlocal
set "HERE=%~dp0"
cd /d "%HERE%"
where python >nul 2>&1
if %errorlevel% equ 0 (
  python "%HERE%dbtool.py" %*
  exit /b %errorlevel%
)
where py >nul 2>&1
if %errorlevel% equ 0 (
  py -3 "%HERE%dbtool.py" %*
  exit /b %errorlevel%
)
echo ERROR: python not found in PATH.
exit /b 1
