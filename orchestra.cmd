@echo off
rem Starts orchestra on Windows. Put this folder on PATH to run it from anywhere.
where /q py.exe && (py -3 "%~dp0orchestra" %* & exit /b)
python "%~dp0orchestra" %*
