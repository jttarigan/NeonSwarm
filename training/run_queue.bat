@echo off
rem Runs every planned experiment one after another, unattended. Double-click and walk away (~11 h on an RTX 3060, 9 runs).
rem Safe to close and start again: finished runs (runs\<name>\metrics.json exists) are skipped, an interrupted
rem run resumes from its runs\<name>\last.pt. The console shows the live progress line; everything is also
rem appended to queue.log (NSFG_LOG). A run takes ~70 min on an RTX 3060; expect the console to move every few seconds.
rem When it is done, double-click pack_results.bat and carry results.zip back to the Mac.
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup_windows.bat first & pause & exit /b 1)
echo ==== queue started %date% %time% ==== >> queue.log

rem --- born-pixel fixes first (nsfg.diagnose: the backward warp cannot place newly born objects; the model
rem     even traded born pixels away on slow/medium motion) ---
call :run fwd-born2-aux-w32 --fwd-warp --born-window 2 --aux-planes --born-weight 32
call :run fwd              --fwd-warp
call :run born2            --born-window 2
call :run bornw32          --born-weight 32
call :run born2-aux        --born-window 2 --aux-planes
call :run born2-aux-w32    --born-window 2 --aux-planes --born-weight 32

rem --- ablations of the pilot (paper table: what do the engine inputs buy?) ---
call :run no-mv            --no-mv
call :run no-masks         --no-masks
call :run no-mv-no-masks   --no-mv --no-masks

echo ==== queue finished %date% %time% ==== >> queue.log
echo.
echo All runs finished. Next: double-click pack_results.bat
pause
exit /b 0

:run
if exist "runs\%1\metrics.json" (echo [skip] %1 already finished & exit /b 0)
echo.
echo ==== %1 : %* ====
echo ==== %1 : %*  (%date% %time%) >> queue.log
set NSFG_LOG=queue.log
.venv\Scripts\python.exe -m nsfg.train --data data\pilot-v0 --name %*
if errorlevel 1 (echo [FAILED] %1 - see queue.log & echo [FAILED] %1 >> queue.log) else (echo [done] %1)
exit /b 0
