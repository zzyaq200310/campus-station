@echo off
cd /d "%~dp0"
call start-campus.cmd --open %*
if errorlevel 1 pause
