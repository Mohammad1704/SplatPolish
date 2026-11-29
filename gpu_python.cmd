@echo off
rem ScanMerge's GPU launcher: runs the processing Python with the C++ and CUDA compilers ready.
rem gsplat builds its GPU code with them the first time it is used (a few minutes, once per computer).
rem Used by Polish, Compare and the 3D view. Choose this file as the GPU launcher in Preferences.
rem
rem It finds everything by itself:
rem   Python                 SCANMERGE_PYTHON (the app sets it from Preferences), else the goris environment
rem   Visual Studio C++      the newest Visual Studio or Build Tools with the C++ workload (via vswhere)
rem   CUDA Toolkit           CUDA_HOME, else CUDA_PATH (set by the CUDA installer)
rem   GPU type               TORCH_CUDA_ARCH_LIST, else asked from nvidia-smi
rem To override any of these, copy gpu_python.example.local.cmd to gpu_python.local.cmd and edit it.
rem Run it without arguments to check the setup: it prints ENVIRONMENT_OK.
setlocal EnableExtensions DisableDelayedExpansion
set "HERE=%~dp0"
if exist "%HERE%gpu_python.local.cmd" call "%HERE%gpu_python.local.cmd"

if not defined SCANMERGE_PYTHON set "SCANMERGE_PYTHON=%USERPROFILE%\AppData\Local\miniforge3\envs\goris\python.exe"
if not exist "%SCANMERGE_PYTHON%" (
  echo ERROR: the processing Python was not found: "%SCANMERGE_PYTHON%"
  exit /b 2
)
for %%I in ("%SCANMERGE_PYTHON%") do set "PYROOT=%%~dpI"

if defined VCVARS64 goto :have_vc
rem (run vswhere from its own folder: the "(x86)" in its path breaks cmd's parsing inside for /f)
if not exist "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" goto :have_vc
pushd "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer"
for /f "usebackq delims=" %%P in (`.\vswhere.exe -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VCVARS64=%%P\VC\Auxiliary\Build\vcvars64.bat"
popd
:have_vc
if not defined VCVARS64 goto :no_vc
if not exist "%VCVARS64%" goto :no_vc

if not defined CUDA_HOME set "CUDA_HOME=%CUDA_PATH%"
if not exist "%CUDA_HOME%\bin\nvcc.exe" (
  echo ERROR: the CUDA Toolkit was not found. Install it, or set CUDA_HOME in gpu_python.local.cmd.
  exit /b 2
)
if not exist "%PYROOT%Scripts\ninja.exe" (
  echo ERROR: ninja is missing from the processing Python. Install it there: python -m pip install ninja
  exit /b 2
)

if defined TORCH_CUDA_ARCH_LIST goto :have_arch
for /f "tokens=1 delims=, " %%A in ('nvidia-smi --query-gpu^=compute_cap --format^=csv^,noheader 2^>nul') do if not defined TORCH_CUDA_ARCH_LIST set "TORCH_CUDA_ARCH_LIST=%%A"
:have_arch

call "%VCVARS64%" >nul
if errorlevel 1 exit /b 2
set "PATH=%PYROOT%Scripts;%CUDA_HOME%\bin;%PATH%"
set "DISTUTILS_USE_SDK=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"

if "%~1"=="" (
  echo ENVIRONMENT_OK  Python "%SCANMERGE_PYTHON%"  CUDA "%CUDA_HOME%"  GPU arch %TORCH_CUDA_ARCH_LIST%
  exit /b 0
)
"%SCANMERGE_PYTHON%" %*
exit /b %ERRORLEVEL%

:no_vc
echo ERROR: Visual Studio C++ build tools were not found. Install "Build Tools for Visual Studio 2022" with the
echo "Desktop development with C++" workload, or set VCVARS64 in gpu_python.local.cmd.
exit /b 2
