@echo off
if not exist "C:\Python314\pythonw.exe" (
  echo Python 3.14 desktop runtime not found. Run main.py in MicroIDE.
  pause
  exit /b 1
)
start "" "C:\Python314\pythonw.exe" "%~dp0main.py"
