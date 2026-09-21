@echo off
REM ---------------------------------------------------------------
REM  Aider su V.O.I.D. con qwen2.5-coder:14b, tutto in locale.
REM
REM  PERCHE' IL PERCORSO E' C:\Users\Alber\aider E NON %APPDATA%
REM  L'app Claude e' un pacchetto Windows Store: tutto cio' che i
REM  suoi processi scrivono sotto %APPDATA% finisce dirottato in
REM  AppData\Local\Packages\Claude_...\LocalCache\Roaming\. Dentro
REM  l'app quei file sembrano esistere; da un terminale normale
REM  %APPDATA% e' quello vero e li' non c'e' niente. Aider va quindi
REM  installato fuori da AppData, in un percorso che nessuno
REM  dirotta. Lo stesso vale per qualunque altro strumento
REM  installato da una sessione di Claude Code su questo computer.
REM
REM  Si chiama il Python dell'ambiente invece dell'aider.exe creato
REM  da uv: quel piccolo exe e' un "trampolino" che rimanda altrove
REM  e qui aveva gia' fallito con "uv trampoline failed to
REM  canonicalize script path".
REM
REM  Le variabili si impostano qui e non si contano su quelle di
REM  sistema: una variabile d'ambiente Utente la vedono solo i
REM  processi nati dopo averla creata, quindi finche' non riavvii
REM  il computer quelle impostate oggi non arrivano dappertutto.
REM ---------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "OLLAMA_API_BASE=http://localhost:11434"
set "AIDER_PY=C:\Users\Alber\aider\tools\aider-chat\Scripts\python.exe"

if not exist "%AIDER_PY%" (
    echo.
    echo   Aider non risulta installato.
    echo   Manca: %AIDER_PY%
    echo.
    pause
    exit /b 1
)

REM Ollama acceso? Senza, Aider direbbe solo "connection error".
curl -s -o nul -m 5 http://localhost:11434/api/tags
if errorlevel 1 (
    echo.
    echo   Ollama non risponde sulla porta 11434.
    echo   Aprilo dalla barra delle applicazioni, oppure lancia: ollama serve
    echo.
    pause
    exit /b 1
)

echo.
echo   Aider ^| qwen2.5-coder:14b in locale ^| ~28 token/s
echo   ------------------------------------------------
echo.
echo     /add ^<file^>    porta un file nel discorso
echo     /drop ^<file^>   lo toglie e libera contesto
echo     /undo          annulla l'ultima modifica
echo     /diff          mostra cosa ha cambiato
echo     /exit          esce
echo.
echo   Prima costruisce la mappa del repo: la prima volta e' lenta.
echo   main.py (4098 righe) non ci sta nel contesto: per quello serve Claude.
echo.

"%AIDER_PY%" -m aider %*

echo.
echo   Aider e' uscito.
pause
endlocal
