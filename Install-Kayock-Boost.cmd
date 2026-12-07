@echo off
"C:\Python314\python.exe" -B "%~dp0install_boost.py"
set "KAYOCK_RC=%ERRORLEVEL%"
pause
exit /b %KAYOCK_RC%
