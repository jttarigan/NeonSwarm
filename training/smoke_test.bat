@echo off
rem 2-minute end-to-end check (tiny training run + tiny evaluation) before committing to the long run.
setlocal
cd /d "%~dp0"
.venv\Scripts\python.exe -m nsfg.train --data data\pilot-v0 --smoke
pause
