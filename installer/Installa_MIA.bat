@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0.."
set "ROOT=%CD%"
echo === Installazione di MIA ===

where python >nul 2>nul
if errorlevel 1 (
  echo Python non trovato. Installa Python 3.11+ da python.org ^(spunta "Add to PATH"^) e rilancia.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\pythonw.exe" (
  echo Creo l'ambiente Python...
  python -m venv .venv || goto :err
)
echo Installo le dipendenze ^(solo la prima volta, puo' richiedere qualche minuto^)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :err

echo Creo il collegamento sul Desktop...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\MIA.lnk');" ^
 "$s.TargetPath='%ROOT%\.venv\Scripts\pythonw.exe';" ^
 "$s.Arguments='\"%ROOT%\main.py\"';" ^
 "$s.WorkingDirectory='%ROOT%';" ^
 "$s.IconLocation='%ROOT%\config\mia.ico';" ^
 "$s.Description='Avvia MIA';" ^
 "$s.Save()" || goto :err

echo Creo anche l'icona nella cartella di MIA...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%ROOT%\Avvia MIA.lnk');" ^
 "$s.TargetPath='%ROOT%\.venv\Scripts\pythonw.exe';" ^
 "$s.Arguments='\"%ROOT%\main.py\"';" ^
 "$s.WorkingDirectory='%ROOT%';" ^
 "$s.IconLocation='%ROOT%\config\mia.ico';" ^
 "$s.Save()"

echo.
echo Fatto! Sul Desktop trovi l'icona MIA: doppio clic e parte, senza riga di comando.
pause
exit /b 0

:err
echo.
echo Qualcosa e' andato storto. Copia il messaggio qui sopra e mandamelo.
pause
exit /b 1
