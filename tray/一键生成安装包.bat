@echo off
setlocal
cd /d "%~dp0\.."
call tray\build_release.bat
if errorlevel 1 exit /b 1
if not exist installer mkdir installer
set PY=D:\software\python\python.exe
if not exist "%PY%" set PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe
if not exist "%PY%" set PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe
if not exist "%PY%" set PY=python
"%PY%" -m PyInstaller --noconfirm --clean --distpath installer --workpath dist\work tray\setup.spec
if errorlevel 1 exit /b 1
echo.
echo Installer: installer\AI-Model-Assistant-Setup.exe
endlocal
