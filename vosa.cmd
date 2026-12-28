@echo off
rem vosa test            runs the whole self-test suite on the real app
rem vosa test quick      the most important ones, about 20 minutes
rem vosa test <name>...  runs only these
setlocal
set "V=%~dp0"
set "TEMP=%V%temp"
set "TMP=%V%temp"
if /i "%~1"=="test" (
  shift
  "%V%bin\python\python.exe" -X utf8 -I "%V%tests\run.py" %2 %3 %4 %5 %6 %7 %8 %9
  exit /b
)
start "" "%V%VOSA.exe"
