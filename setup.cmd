@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" goto install
for %%V in (3.12 3.11) do (
  py -%%V -c "import venv" >nul 2>&1 && (
    py -%%V -m venv .venv || goto failed
    goto install
  )
)
python -c "import sys; sys.exit(sys.version_info[:2] not in ((3,11),(3,12)))" >nul 2>&1
if errorlevel 1 (
  echo Install Python 3.12 from python.org with the Python launcher or add Python to PATH.
  goto failed
)
python -m venv .venv || goto failed
:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
".venv\Scripts\python.exe" -m pip check || goto failed
".venv\Scripts\python.exe" -m scripts.windows setup || goto failed
echo Setup complete. Run start.cmd to open CareerCompanion.
if not defined CI pause
exit /b 0
:failed
echo Setup failed. Check the messages above.
if not defined CI pause
exit /b 1
