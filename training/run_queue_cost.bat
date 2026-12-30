@echo off
rem Round 3 — cheaper fusion cores for the phones (FG cost push, 2026-10-02). Same data and recipe as the pilot; only
rem the NPU part's size changes (--width / --scale / --fuse-down), so each run answers "what quality does this
rem much cheaper core lose?". Start it AFTER run_queue.bat has finished (one GPU, one queue at a time).
rem Safe to close and start again: finished runs (runs\<name>\metrics.json exists) are skipped, an interrupted run
rem resumes from its runs\<name>\last.pt. Everything is also appended to queue.log. Expect ~3 h on an RTX 3060.
rem When it is done, double-click pack_results.bat and carry results.zip back to the Mac.
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup_windows.bat first & pause & exit /b 1)
echo ==== cost queue started %date% %time% ==== >> queue.log

rem --- the pilot is 3.36 GMAC, 6.6 ms on the iPhone 12 Neural Engine. The latency sweep (2026-10-02,
rem     results/ios/NeonSwarmResults/2026-10-02T07-31-30/fg_sweep.json) showed the ANE time follows the INPUT tensor
rem     size, not GMAC: narrower/shallower full-resolution cores stay at 5.9-6.8 ms, half-resolution cores (fuse-down 2)
rem     run in 1.4-2.3 ms. Width 32 on the 160x90 grid (fuse-down 2 or scale 8 at 720x1280) is rejected by the ANE
rem     compiler (CPU fallback) - avoided here. ---
call :run cost-fd2-w48     --fuse-down 2 --width 48
call :run cost-fd2-w16     --fuse-down 2 --width 16
call :run cost-fd2-s8      --fuse-down 2 --scale 8

echo ==== cost queue finished %date% %time% ==== >> queue.log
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
