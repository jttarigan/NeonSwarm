@echo off
rem One-time setup on a Windows PC with an NVIDIA GPU. Needs only a recent NVIDIA driver (no CUDA toolkit,
rem no Python, no admin rights): uv downloads Python 3.12 and PyTorch with its own CUDA runtime into .venv here.
setlocal
cd /d "%~dp0"
if "%TORCH_CUDA%"=="" set TORCH_CUDA=cu126
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul || powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
where uv >nul 2>nul || (echo uv could not be installed - see https://docs.astral.sh/uv/ & pause & exit /b 1)
uv venv --python 3.12 --allow-existing .venv || (pause & exit /b 1)
uv pip install --python .venv\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/%TORCH_CUDA% || (pause & exit /b 1)
uv pip install --python .venv\Scripts\python.exe -r requirements.txt || (pause & exit /b 1)
.venv\Scripts\python.exe -m nsfg.check
echo.
echo Setup finished. Next: double-click train.bat
pause
