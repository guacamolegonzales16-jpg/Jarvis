@echo off
chcp 65001 >nul
REM Collega Google Calendar a V.O.I.D. Si lancia con un DOPPIO CLIC.
REM Si mette nella cartella di questo file, non in quella da cui e stato lanciato.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto senza_venv
".venv\Scripts\python.exe" setup_calendar_bridge.py
goto fine
:senza_venv
echo.
echo   Non trovo  .venv\Scripts\python.exe  in questa cartella:
echo   %~dp0
echo.
echo   Il progetto ha bisogno del suo ambiente Python: senza, non parte niente.
echo.
:fine
echo.
pause
