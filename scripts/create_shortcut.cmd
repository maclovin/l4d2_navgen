@echo off
rem Adds an "L4D2 Navgen GUI" shortcut to the Desktop and the Start menu. It opens
rem "L4D2 Navgen GUI.exe" from the folder above, or else l4d2_navgen_gui.pyw with pythonw.
setlocal
for %%D in ("%~dp0..") do set "ROOT=%%~fD"
set "RC=0"

if exist "%ROOT%\L4D2 Navgen GUI.exe" (
    set "NG_TARGET=%ROOT%\L4D2 Navgen GUI.exe"
    set "NG_ARGS="
    set "NG_ICON=%ROOT%\L4D2 Navgen GUI.exe,0"
    goto :create
)

if not exist "%ROOT%\l4d2_navgen_gui.pyw" (
    echo l4d2_navgen_gui.pyw was not found. Keep this file in the scripts folder of l4d2_navgen.
    goto :fail
)

set "PYEXE="
set "CHECK=import sys, tkinter; assert sys.version_info >= (3, 8); print(sys.executable)"
for /f "delims=" %%E in ('py -3 -c "%CHECK%" 2^>nul') do set "PYEXE=%%E"
if not defined PYEXE for /f "delims=" %%E in ('python -c "%CHECK%" 2^>nul') do set "PYEXE=%%E"
if not defined PYEXE (
    echo Python 3.8 or newer, with tkinter, was not found.
    echo Install it from https://www.python.org, or use the .exe made by scripts\build_exe.cmd.
    goto :fail
)
for %%F in ("%PYEXE%") do set "PYW=%%~dpFpythonw.exe"
if not exist "%PYW%" (
    echo pythonw.exe was not found next to "%PYEXE%".
    goto :fail
)
set "NG_TARGET=%PYW%"
set "NG_ARGS="%ROOT%\l4d2_navgen_gui.pyw""
set "NG_ICON=%ROOT%\assets\l4d2_navgen_gui.ico,0"

:create
set "NG_DIR=%ROOT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$ErrorActionPreference = 'Stop';" ^
    "$shell = New-Object -ComObject WScript.Shell;" ^
    "foreach ($folder in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) {" ^
    "    $path = Join-Path $folder 'L4D2 Navgen GUI.lnk';" ^
    "    $link = $shell.CreateShortcut($path);" ^
    "    $link.TargetPath = $env:NG_TARGET;" ^
    "    $link.Arguments = $env:NG_ARGS;" ^
    "    $link.WorkingDirectory = $env:NG_DIR;" ^
    "    $link.IconLocation = $env:NG_ICON;" ^
    "    $link.Description = 'Generates the navmesh of a Left 4 Dead 2 map';" ^
    "    $link.Save();" ^
    "    Write-Host ('Created ' + $path)" ^
    "}" || goto :fail
echo.
echo It opens: %NG_TARGET% %NG_ARGS%
goto :end

:fail
echo.
echo The shortcut was not created.
set "RC=1"

:end
if not defined NOPAUSE pause
exit /b %RC%
