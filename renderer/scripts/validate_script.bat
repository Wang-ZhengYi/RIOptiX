@echo off
setlocal EnableExtensions

set "ROOT=%~dp0.."
set "EXE=%ROOT%\build\Release\dm3dscatter_win.exe"
set "DATA=%~1"
set "SCRIPT=%~2"
if "%DATA%"=="" set "DATA=%ROOT%\..\data\particles_L250_density.bin"
if "%SCRIPT%"=="" set "SCRIPT=%ROOT%\..\config\camera_keyframes_template_4k120_full_particles.csv"

if not exist "%EXE%" (
  echo ERROR: renderer not found: %EXE%
  exit /b 1
)

"%EXE%" --data "%DATA%" --script "%SCRIPT%" --res 3840x2160 --fps 120 --dry-run
exit /b %errorlevel%
