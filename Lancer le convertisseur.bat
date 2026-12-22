@echo off
title Convertisseur
cd /d "%~dp0"
rem On appelle Python directement : sur certains PC, double-cliquer sur un .pyw ne fait rien.
rem Le test "-c" ecarte le faux Python du Microsoft Store, qui existe sans etre installe.
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 (
  set "PY=py -3"
  set "PYW=pyw -3"
  goto modules
)
python -c "import sys" >nul 2>nul
if not errorlevel 1 (
  set "PY=python"
  set "PYW=pythonw"
  goto modules
)
goto absent

:modules
rem Pillow (images) et pypdf (PDF) : installes une seule fois, au premier lancement.
%PY% -c "import PIL, pypdf" >nul 2>nul
if errorlevel 1 (
  echo Premier lancement : installation de Pillow et pypdf...
  %PY% -m pip install --user --disable-pip-version-check -r "%~dp0requirements.txt"
  if errorlevel 1 (
    echo.
    echo L'installation a echoue. Les videos et les sons marcheront, mais pas les images ni les PDF.
    pause
  )
)
start "" %PYW% "%~dp0Convertisseur.pyw" %*
exit /b 0

:absent
echo Python est introuvable sur ce PC.
echo.
echo Installe-le depuis https://www.python.org/downloads/
echo en cochant "Add python.exe to PATH", puis relance ce fichier.
echo.
pause
