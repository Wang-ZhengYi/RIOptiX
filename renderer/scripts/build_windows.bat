@echo off
REM ------------------------------------------------------------------
REM Build dm3dscatter-win (Windows + CUDA)
REM Requirements: Visual Studio 2022 (MSVC) + CUDA 12.x Toolkit + CMake >= 3.18
REM Set GPU arch as needed: cmake -DCMAKE_CUDA_ARCHITECTURES=89   (RTX40xx)
REM   RTX 30xx=86, RTX 40xx=89, RTX 50xx=120, A100/H100=80/90
REM ------------------------------------------------------------------
setlocal
set "ROOT=%~dp0.."
set "ARCH=%~1"
if "%ARCH%"=="" set "ARCH=86"

where cmake >nul 2>nul || (
  echo ERROR: cmake was not found in PATH.
  exit /b 1
)
where nvcc >nul 2>nul || (
  echo ERROR: nvcc was not found in PATH. Install CUDA Toolkit 12.x.
  exit /b 1
)

if not defined VSWHERE (
  set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
)
if not exist "%VSWHERE%" (
  echo ERROR: vswhere.exe was not found. Install Visual Studio 2022 C++ tools.
  exit /b 1
)

for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -property installationPath`) do set "VSROOT=%%i"
if not defined VSROOT (
  echo ERROR: Visual Studio not found.
  exit /b 1
)
echo VS: %VSROOT%

set "GEN=Visual Studio 17 2022"
set "BUILD_DIR=%ROOT%\build"

echo CUDA architecture: %ARCH%
set "OPTIX_ARG="
if defined OPTIX_ROOT set "OPTIX_ARG=-DOPTIX_ROOT=%OPTIX_ROOT%"
cmake -S "%ROOT%" -B "%BUILD_DIR%" -G "%GEN%" -A x64 -DCMAKE_CUDA_ARCHITECTURES=%ARCH% %OPTIX_ARG% || exit /b 1

cmake --build "%BUILD_DIR%" --config Release || exit /b 1

echo.
echo Build OK. Binary at:
echo   %BUILD_DIR%\Release\dm3dscatter_win.exe
echo.
echo Quick test: run scripts\example_run.bat after putting data + csv in place.
endlocal
