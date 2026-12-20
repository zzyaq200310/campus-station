@echo off
setlocal
cd /d "%~dp0"
set "CAMPUS_IP="
for /f "delims=" %%I in ('powershell -NoProfile -Command "(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } | Select-Object -First 1).IPv4Address.IPAddress | Select-Object -First 1"') do set "CAMPUS_IP=%%I"
if not defined CAMPUS_IP (
  echo Connect to Wi-Fi and try again.
  pause
  exit /b 1
)
echo LAN IP: %CAMPUS_IP%. Use the URL and configured port printed by the server below.
call "%~dp0start-campus.cmd" --host %CAMPUS_IP%
