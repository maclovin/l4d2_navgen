@echo off
rem Builds bin\L4d2 Navgen\ and bin\L4d2 Navgen.zip, which run without Python.
rem Needs Python, and internet once to install PyInstaller into build\venv.
setlocal
cd /d "%~dp0.."
set "RC=0"

set "PY="
py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY (
    echo Python 3 was not found. Install it from https://www.python.org and try again.
    goto :fail
)

if not exist "build\venv\Scripts\python.exe" (
    echo Creating build\venv...
    %PY% -m venv build\venv || goto :fail
)
set "VPY=build\venv\Scripts\python.exe"
"%VPY%" -m pip install --upgrade --disable-pip-version-check pyinstaller || goto :fail

"%VPY%" -m PyInstaller scripts\l4d2_navgen.spec --noconfirm --clean ^
    --distpath build\dist --workpath build\pyinstaller || goto :fail

set "OUT=build\dist\L4d2 Navgen"
for %%F in (README.md LICENSE l4d2_navgen.ini) do (
    copy /y "%%F" "%OUT%\" >nul || goto :fail
)
mkdir "%OUT%\scripts" 2>nul
copy /y "scripts\create_shortcut.cmd" "%OUT%\scripts\" >nul || goto :fail
xcopy /e /i /q /y docs "%OUT%\docs" >nul || goto :fail

rem PyInstaller replaces its output folder; mirroring into bin instead keeps a File Explorer
rem window open on it working. robocopy fails with 8 or more.
robocopy "%OUT%" "bin\L4d2 Navgen" /mir /r:2 /w:1 /njh /njs /nfl /ndl /np >nul
if errorlevel 8 (
    echo Could not update bin\L4d2 Navgen. Close L4D2 Navgen GUI if it is open, and try again.
    goto :fail
)
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "Compress-Archive -Path 'bin\L4d2 Navgen' -DestinationPath 'bin\L4d2 Navgen.zip' -Force" ^
    || goto :fail
rem Otherwise Windows keeps showing the old icons of the rebuilt programs.
ie4uinit.exe -show >nul 2>&1

echo.
echo Done:
echo   bin\L4d2 Navgen\L4D2 Navgen GUI.exe
echo   bin\L4d2 Navgen.zip
goto :end

:fail
echo.
echo The build failed.
set "RC=1"

:end
if not defined NOPAUSE pause
exit /b %RC%
