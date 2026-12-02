@echo off
rem Trains the pilot model and evaluates it. Extra arguments are passed on, e.g.:  train.bat --name nomv --no-mv
rem Safe to close and start again: it resumes from runs\<name>\last.pt.
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup_windows.bat first & pause & exit /b 1)
.venv\Scripts\python.exe -m nsfg.train --data data\pilot-v0 %*
pause
