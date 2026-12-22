@echo off
title Installer le convertisseur
cd /d "%~dp0"
echo.
echo  Ce programme installe ce dont le convertisseur a besoin :
echo    - Python   (le convertisseur est ecrit avec)
echo    - yt-dlp   (telecharge les liens)
echo    - ffmpeg   (convertit les videos et les sons)
echo.
echo  Ce qui est deja installe n'est pas touche.
echo.
pause

where winget >nul 2>nul
if errorlevel 1 (
  echo.
  echo  winget est introuvable. Installe "Programme d'installation d'application"
  echo  depuis le Microsoft Store, puis relance ce fichier.
  echo.
  pause
  exit /b 1
)

set "MANQUE="
py -3 -c "import sys" >nul 2>nul || python -c "import sys" >nul 2>nul || call :installer "Python" Python.Python.3.13
call :present yt-dlp || call :installer "yt-dlp" yt-dlp.yt-dlp
call :present ffmpeg || call :installer "ffmpeg" Gyan.FFmpeg

if exist "%ProgramFiles%\LibreOffice\program\soffice.exe" goto fin
echo.
echo  LibreOffice (gratuit, environ 350 Mo) sert a convertir Word, Excel et PowerPoint.
choice /c ON /n /m " L'installer aussi ? [O/N] "
if errorlevel 2 goto fin
call :installer "LibreOffice" TheDocumentFoundation.LibreOffice

:fin
echo.
if defined MANQUE (
  echo  Installation incomplete :%MANQUE%
  echo  Relance ce fichier, ou suis "Installer a la main" dans README.md.
) else (
  echo  Tout est pret. Double-clique sur "Lancer le convertisseur.bat".
)
echo.
pause
exit /b 0

:present
where %1 >nul 2>nul && exit /b 0
rem winget installe parfois un programme sans que le PATH soit deja a jour
dir /s /b "%LOCALAPPDATA%\Microsoft\WinGet\Packages\%1.exe" >nul 2>nul && exit /b 0
exit /b 1

:installer
echo.
echo  Installation de %~1...
call winget install --exact --id %2 --source winget
if errorlevel 1 set "MANQUE=%MANQUE% %~1"
exit /b 0
