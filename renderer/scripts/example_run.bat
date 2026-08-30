@echo off
REM ------------------------------------------------------------------
REM Example: render a video from keyframes CSV.
REM Replace the paths below with a particle bin and any existing camera CSV.
REM ------------------------------------------------------------------
setlocal
set "ROOT=%~dp0.."
set "EXE=%ROOT%\build\Release\dm3dscatter_win.exe"

if not exist "%EXE%" (
  echo Run build_windows.bat first.
  exit /b 1
)

"%EXE%" ^
  --data D:\data\particles_L250_density.bin ^
  --script "%ROOT%\..\config\camera_keyframes_template_4k120_full_particles.csv" ^
  --output "%ROOT%\..\..\output\videos\dm_halo_example.mp4" ^
  --res 1920x1080 --fps 60 ^
  --ffmpeg ffmpeg.exe ^
  --chunk-frames 200

endlocal
