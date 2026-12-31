@echo off
python "%~dp0app\server.py" %*
if errorlevel 1 pause
