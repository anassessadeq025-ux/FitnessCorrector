@echo off
rem Fitness Corrector - installation au premier lancement puis demarrage
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || python -m venv .venv || goto :error
)
.venv\Scripts\python.exe -c "import flask" 2>nul || .venv\Scripts\python.exe -m pip install -r requirements.txt || goto :error
if not exist static\vision\VERSION.txt .venv\Scripts\python.exe download_vision.py
start "" cmd /c "timeout /t 4 >nul & start http://127.0.0.1:5000"
.venv\Scripts\python.exe app.py
goto :eof
:error
echo Installation impossible : verifiez que Python 3.10 ou plus est installe.
pause
