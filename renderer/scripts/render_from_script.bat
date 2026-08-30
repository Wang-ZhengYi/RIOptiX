@echo off
setlocal EnableExtensions

set "ROOT=%~dp0.."
set "EXE=%ROOT%\build\Release\dm3dscatter_win.exe"
set "DEFAULT_DATA=%ROOT%\..\data\particles_L250_density.bin"
set "DEFAULT_SCRIPT=%ROOT%\..\config\camera_keyframes_template_4k120_full_particles.csv"
set "DEFAULT_OUTPUT=%ROOT%\..\..\output\videos\dm_halo_script_render.mp4"

set "DATA=%~1"
set "SCRIPT=%~2"
set "OUTPUT=%~3"
set "FFMPEG=%~4"
set "CRF=%~5"
set "BACKEND=%~6"

if "%DATA%"=="" (
  set "DATA=%DEFAULT_DATA%"
  set /p "DATA_INPUT=Particle density .bin [%DEFAULT_DATA%]: "
  if defined DATA_INPUT set "DATA=%DATA_INPUT%"
)
if "%SCRIPT%"=="" (
  set "SCRIPT=%DEFAULT_SCRIPT%"
  set /p "SCRIPT_INPUT=Camera CSV script [%DEFAULT_SCRIPT%]: "
  if defined SCRIPT_INPUT set "SCRIPT=%SCRIPT_INPUT%"
)
if "%OUTPUT%"=="" (
  set "OUTPUT=%DEFAULT_OUTPUT%"
  set /p "OUTPUT_INPUT=Output MP4 [%DEFAULT_OUTPUT%]: "
  if defined OUTPUT_INPUT set "OUTPUT=%OUTPUT_INPUT%"
)
if "%FFMPEG%"=="" (
  if exist "%ROOT%\..\.tools\ffmpeg\ffmpeg.exe" (
    set "FFMPEG=%ROOT%\..\.tools\ffmpeg\ffmpeg.exe"
  ) else (
    set "FFMPEG=ffmpeg.exe"
  )
)
if "%CRF%"=="" set "CRF=10"
if "%BACKEND%"=="" set "BACKEND=optix"

if not exist "%EXE%" (
  echo ERROR: renderer not found: %EXE%
  echo Run build_windows.bat first.
  exit /b 1
)
if not exist "%DATA%" (
  echo ERROR: particle data not found: %DATA%
  exit /b 1
)
if not exist "%SCRIPT%" (
  echo ERROR: camera script not found: %SCRIPT%
  exit /b 1
)

for %%i in ("%OUTPUT%") do if not exist "%%~dpi" mkdir "%%~dpi"

"%EXE%" ^
  --backend "%BACKEND%" ^
  --data "%DATA%" ^
  --script "%SCRIPT%" ^
  --output "%OUTPUT%" ^
  --res 3840x2160 --fps 120 ^
  --ffmpeg "%FFMPEG%" ^
  --crf "%CRF%" --preset slow ^
  --chunk-frames 200

if errorlevel 1 exit /b %errorlevel%
echo Render complete: %OUTPUT%
endlocal
