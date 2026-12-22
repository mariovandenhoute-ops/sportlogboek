@echo off
set "SCRIPT=C:\sportlogboek\garmin_sync.py"
set "DOEL=C:\sportlogboek"

if not exist "%SCRIPT%" (
    echo Script niet gevonden: %SCRIPT%
    pause
    exit /b 1
)

cd /d "%DOEL%"
py "%SCRIPT%"
if errorlevel 1 (
    echo garmin_sync.py is mislukt. Push wordt afgebroken.
    pause
    exit /b 1
)

git status --short garmin_archive.json | findstr /r "." >nul
if errorlevel 1 (
    echo Geen nieuwe wijzigingen in garmin_archive.json gevonden.
    pause
    exit /b 0
)

git add garmin_archive.json
git commit -m "Update garmin_archive.json (%date% %time%)"
git push

echo.
echo Klaar! Over ongeveer 1 minuut is je Sportlogboek bijgewerkt op GitHub Pages.
pause
