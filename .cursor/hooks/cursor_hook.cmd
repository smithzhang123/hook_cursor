@echo off
REM The installed tray already registers a user-level hook. Running the same
REM interceptor here would duplicate user_message in this workspace.
if exist "%LOCALAPPDATA%\AI-model-assistant\hook\hook.exe" (
  echo {"continue": true}
  exit /b 0
)
if exist "D:\software\python\python.exe" (
  "D:\software\python\python.exe" -u "D:\project\hook_cursor\hook\hook.py"
  exit /b %ERRORLEVEL%
)
python -u "D:\project\hook_cursor\hook\hook.py"
