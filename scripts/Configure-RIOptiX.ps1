[CmdletBinding()]
param(
    [string]$InstallRoot = (Split-Path -Parent $PSScriptRoot),
    [switch]$Silent
)

$ErrorActionPreference = 'Stop'
$stateRoot = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'RIOptiX'
New-Item -ItemType Directory -Path $stateRoot -Force | Out-Null

if (-not ('RIOptiX.NativeProbe' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
namespace RIOptiX {
    public static class NativeProbe {
        [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)]
        public static extern IntPtr LoadLibrary(string name);
        [DllImport("kernel32.dll")]
        public static extern bool FreeLibrary(IntPtr handle);
    }
}
'@
}

function Test-NativeLibrary([string]$Name) {
    $handle = [RIOptiX.NativeProbe]::LoadLibrary($Name)
    if ($handle -eq [IntPtr]::Zero) { return $false }
    [void][RIOptiX.NativeProbe]::FreeLibrary($handle)
    return $true
}

$os = Get-CimInstance Win32_OperatingSystem
$computer = Get-CimInstance Win32_ComputerSystem
$gpus = @(Get-CimInstance Win32_VideoController)
$nvidia = @($gpus | Where-Object { $_.Name -match 'NVIDIA' })
$is64 = [Environment]::Is64BitOperatingSystem
$build = [int]$os.BuildNumber
$windowsSupported = $is64 -and $build -ge 17763
$cudaDriver = Test-NativeLibrary 'nvcuda.dll'
$optixRuntime = Test-NativeLibrary 'nvoptix.dll'
$optixProbe = Join-Path $InstallRoot 'bin\dm_optix_smoke.exe'
if (Test-Path -LiteralPath $optixProbe -PathType Leaf) {
    try {
        $probeProcess = Start-Process -FilePath $optixProbe -WorkingDirectory (Split-Path -Parent $optixProbe) `
            -WindowStyle Hidden -Wait -PassThru
        $optixRuntime = $probeProcess.ExitCode -eq 0
    } catch {
        $optixRuntime = $false
    }
}
$recommended = if ($windowsSupported -and $nvidia.Count -gt 0 -and $cudaDriver -and $optixRuntime) {
    'optix'
} elseif ($windowsSupported -and $nvidia.Count -gt 0 -and $cudaDriver) {
    'cuda'
} else {
    'unsupported'
}

$driverVersion = ''
$smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if ($smi) {
    try { $driverVersion = ((& $smi.Source --query-gpu=driver_version --format=csv,noheader 2>$null | Select-Object -First 1) -as [string]).Trim() } catch {}
}

$profile = [ordered]@{
    schema = 1
    configured_at = (Get-Date).ToString('o')
    install_root = [IO.Path]::GetFullPath($InstallRoot)
    os_caption = [string]$os.Caption
    os_version = [string]$os.Version
    os_build = $build
    architecture = if ($is64) { 'x64' } else { 'x86' }
    windows_supported = $windowsSupported
    gpu_name = if ($nvidia.Count) { [string]$nvidia[0].Name } else { [string]($gpus | Select-Object -First 1).Name }
    nvidia_driver = $driverVersion
    cuda_driver_available = $cudaDriver
    optix_runtime_available = $optixRuntime
    recommended_backend = $recommended
    logical_processors = [int]$computer.NumberOfLogicalProcessors
    memory_gib = [math]::Round([double]$computer.TotalPhysicalMemory / 1GB, 1)
}

$jsonPath = Join-Path $stateRoot 'hardware.json'
$profile | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $jsonPath -Encoding UTF8
$reportPath = Join-Path $InstallRoot 'environment-report.txt'
@(
    'RIOptiX environment report'
    "Configured: $($profile.configured_at)"
    "Windows: $($profile.os_caption) $($profile.os_version) (build $build, $($profile.architecture))"
    "GPU: $($profile.gpu_name)"
    "NVIDIA driver: $driverVersion"
    "CUDA driver API: $cudaDriver"
    "OptiX runtime: $optixRuntime"
    "Recommended backend: $recommended"
    "CPU threads: $($profile.logical_processors)"
    "Memory: $($profile.memory_gib) GiB"
) | Set-Content -LiteralPath $reportPath -Encoding UTF8

if (-not $Silent) {
    $message = if ($recommended -eq 'optix') {
        "环境配置完成。已选择 OptiX。`n`n报告：$reportPath"
    } elseif ($recommended -eq 'cuda') {
        "检测到 CUDA，但 OptiX 运行时不可用。已选择 CUDA；更新 NVIDIA 驱动后可重新配置。`n`n报告：$reportPath"
    } else {
        "未检测到可用的 64 位 NVIDIA CUDA 环境。RIOptiX 可以安装和打开，但渲染前需要安装兼容的 NVIDIA 驱动。`n`n报告：$reportPath"
    }
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show($message, 'RIOptiX 环境配置') | Out-Null
}

exit 0
