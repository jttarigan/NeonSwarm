@echo off
rem Zips the small result files of every run (metrics, curve, weights, ONNX; NOT last.pt) into results.zip.
setlocal
cd /d "%~dp0"
if exist results.zip del results.zip
rem tar is built into Windows 10+ and keeps the runs\<name>\ layout.
set LOG=
if exist queue.log set LOG=queue.log
tar --exclude=last.pt --exclude=*smoke* -a -cf results.zip %LOG% runs
if errorlevel 1 (echo packing failed & pause & exit /b 1)
echo.
echo results.zip is ready in this folder - copy it to the Mac: NeonSwarm\training\  then run  tools/import_training_results.sh
pause
