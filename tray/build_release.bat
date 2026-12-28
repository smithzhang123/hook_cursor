@echo off
setlocal
set PY=D:\software\python\python.exe
if not exist "%PY%" set PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe
if not exist "%PY%" set PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe
if not exist "%PY%" set PY=python
cd /d "%~dp0\.."

"%PY%" -m pip install -q -r tray\requirements.txt pyinstaller
if errorlevel 1 exit /b 1

"%PY%" -m PyInstaller --noconfirm --clean --distpath dist\build --workpath dist\work tray\AI-model-assistant.spec
if errorlevel 1 exit /b 1
"%PY%" -m PyInstaller --noconfirm --clean --distpath dist\build --workpath dist\work tray\hook_runner.spec
if errorlevel 1 exit /b 1

"%PY%" tray\make_release_dir.py
if errorlevel 1 exit /b 1

echo.
echo Release folder: dist\AI-model-assistant
echo Zip: dist\AI-model-assistant.zip
endlocal
