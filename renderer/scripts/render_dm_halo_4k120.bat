@echo off
setlocal

set "ROOT=%~dp0.."
set "EXE=%ROOT%\build\Release\dm3dscatter_win.exe"
set "CAM=%ROOT%\..\config\camera_keyframes_template_4k120_full_particles.csv"
set "OUT=%ROOT%\..\..\output\videos\dm_halo_4k120_full_particles.mp4"

if "%~1"=="" (
  echo Usage: %~nx0 ^<particles_L250_density.bin^> [ffmpeg.exe] [crf]
  echo Example: %~nx0 D:\data\particles_L250_density.bin C:\ffmpeg\bin\ffmpeg.exe 10
  exit /b 2
)

set "DATA=%~1"
set "FFMPEG=%~2"
set "CRF=%~3"
if "%FFMPEG%"=="" set "FFMPEG=ffmpeg.exe"
if "%CRF%"=="" set "CRF=10"

if not exist "%EXE%" (
  echo ERROR: renderer not found: %EXE%
  echo Run build_windows.bat first.
  exit /b 1
)
if not exist "%DATA%" (
  echo ERROR: particle data not found: %DATA%
  exit /b 1
)
if not exist "%CAM%" (
  echo ERROR: keyframe CSV not found: %CAM%
  exit /b 1
)

call "%~dp0render_from_script.bat" "%DATA%" "%CAM%" "%OUT%" "%FFMPEG%" "%CRF%"

if errorlevel 1 exit /b %errorlevel%
echo Output: %OUT%
endlocal
