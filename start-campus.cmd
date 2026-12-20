@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" goto local
py -3 -c "import flask" >nul 2>&1 && goto launcher
python campus_server.py %*
exit /b %errorlevel%
:local
".venv\Scripts\python.exe" campus_server.py %*
exit /b %errorlevel%
:launcher
py -3 campus_server.py %*
exit /b %errorlevel%
