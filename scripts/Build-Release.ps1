[CmdletBinding()]
param(
    [string]$PythonExe = '',
    [string]$ISCC = '',
    [switch]$SkipGuiBuild,
    [switch]$SkipInstaller
)

$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$rendererRoot = Join-Path $repoRoot 'renderer'
$releaseRoot = Join-Path $rendererRoot 'build\Release'
$portableRoot = Join-Path $repoRoot 'dist\RIOptiX'
$installerRoot = Join-Path $repoRoot 'dist\installer'
$version = (Get-Content -LiteralPath (Join-Path $repoRoot 'VERSION') -Raw).Trim()

function Copy-Required([string]$Source, [string]$Destination) {
    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) { throw "Missing release input: $Source" }
    New-Item -ItemType Directory -Path (Split-Path -Parent $Destination) -Force | Out-Null
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
}

New-Item -ItemType Directory -Path $portableRoot,$installerRoot -Force | Out-Null

if (-not $SkipGuiBuild) {
    if (-not $PythonExe) {
        $bundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
        if (Test-Path -LiteralPath $bundled) { $PythonExe = $bundled }
        elseif (Get-Command python.exe -ErrorAction SilentlyContinue) { $PythonExe = (Get-Command python.exe).Source }
        else { throw 'Python was not found. Pass Python 3.11/3.12 with -PythonExe.' }
    }
    $pythonDeps = Join-Path $repoRoot '.tools\python'
    if (-not (Test-Path -LiteralPath (Join-Path $pythonDeps 'PyInstaller')) -or
        -not (Test-Path -LiteralPath (Join-Path $pythonDeps 'numpy')) -or
        -not (Test-Path -LiteralPath (Join-Path $pythonDeps 'h5py')) -or
        -not (Test-Path -LiteralPath (Join-Path $pythonDeps 'astropy'))) {
        throw "Build dependencies are missing. Run: & '$PythonExe' -m pip install --target '$pythonDeps' -r '$repoRoot\requirements-build.txt'"
    }
    $oldPythonPath = $env:PYTHONPATH
    $env:PYTHONPATH = $pythonDeps
    try {
        & $PythonExe -m PyInstaller --noconfirm --clean --onefile --windowed --name RIOptiX `
            --paths (Join-Path $repoRoot 'app') `
            --distpath (Join-Path $rendererRoot 'build\rioptix-dist') `
            --workpath (Join-Path $rendererRoot 'build\rioptix-work') `
            --specpath (Join-Path $rendererRoot 'build\rioptix-spec') `
            (Join-Path $repoRoot 'app\render_gui.py')
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed: $LASTEXITCODE" }
    } finally {
        $env:PYTHONPATH = $oldPythonPath
    }
    Copy-Required (Join-Path $rendererRoot 'build\rioptix-dist\RIOptiX.exe') (Join-Path $portableRoot 'RIOptiX.exe')
}

Copy-Required (Join-Path $releaseRoot 'dm3dscatter_win.exe') (Join-Path $portableRoot 'bin\dm3dscatter_win.exe')
Copy-Required (Join-Path $releaseRoot 'optix_splat.ptx') (Join-Path $portableRoot 'bin\optix_splat.ptx')
$optixProbeCandidates = @((Join-Path $releaseRoot 'dm_optix_smoke.exe'), (Join-Path $rendererRoot 'build\dm_optix_smoke.exe'))
$optixProbe = $optixProbeCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if ($optixProbe) { Copy-Required $optixProbe (Join-Path $portableRoot 'bin\dm_optix_smoke.exe') }
Copy-Required (Join-Path $repoRoot 'config\camera_keyframes_template_4k120_full_particles.csv') `
    (Join-Path $portableRoot 'config\camera_keyframes_template_4k120_full_particles.csv')
Copy-Required (Join-Path $repoRoot '.tools\ffmpeg\ffmpeg.exe') (Join-Path $portableRoot 'runtime\ffmpeg.exe')
Copy-Required (Join-Path $repoRoot 'scripts\Configure-RIOptiX.ps1') (Join-Path $portableRoot 'scripts\Configure-RIOptiX.ps1')
Copy-Required (Join-Path $repoRoot 'README.md') (Join-Path $portableRoot 'README.md')
Copy-Required (Join-Path $repoRoot 'VERSION') (Join-Path $portableRoot 'VERSION')
Copy-Required (Join-Path $repoRoot 'NOTICE.md') (Join-Path $portableRoot 'NOTICE.md')
Copy-Item -LiteralPath (Join-Path $repoRoot 'docs') -Destination $portableRoot -Recurse -Force
foreach ($runtime in 'msvcp140.dll','vcruntime140.dll','vcruntime140_1.dll') {
    Copy-Required (Join-Path $env:WINDIR "System32\$runtime") (Join-Path $portableRoot "bin\$runtime")
}

$componentFiles = @('RIOptiX.exe','bin\dm3dscatter_win.exe','bin\dm_optix_smoke.exe','bin\optix_splat.ptx',
    'config\camera_keyframes_template_4k120_full_particles.csv','runtime\ffmpeg.exe') |
    Where-Object { Test-Path -LiteralPath (Join-Path $portableRoot $_) }
$componentRecords = foreach ($relative in $componentFiles) {
    $file = Get-Item -LiteralPath (Join-Path $portableRoot $relative)
    [ordered]@{ path=$relative.Replace('\','/'); bytes=$file.Length; sha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $file.FullName).Hash }
}
[ordered]@{
    product='RIOptiX'; version=$version; architecture='x64'
    built_at=(Get-Date).ToUniversalTime().ToString('o'); components=@($componentRecords)
} | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $portableRoot 'release-manifest.json') -Encoding UTF8

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repoRoot 'scripts\Configure-RIOptiX.ps1') `
    -InstallRoot $portableRoot -Silent
if ($LASTEXITCODE -ne 0) { throw "Hardware configuration failed: $LASTEXITCODE" }

if (-not $SkipInstaller) {
    if (-not $ISCC) {
        $candidates = @((Join-Path $repoRoot '.tools\Inno Setup 6\ISCC.exe'),
            "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "$env:ProgramFiles(x86)\Inno Setup 6\ISCC.exe",
            "$env:ProgramFiles\Inno Setup 6\ISCC.exe")
        $ISCC = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    }
    if (-not $ISCC) { throw 'Inno Setup 6 was not found. Use -SkipInstaller for a portable-only build.' }
    & $ISCC "/DMyAppVersion=$version" (Join-Path $repoRoot 'installer\RIOptiX.iss')
    if ($LASTEXITCODE -ne 0) { throw "Installer build failed: $LASTEXITCODE" }
}

$hashTargets = @((Join-Path $portableRoot 'RIOptiX.exe'))
if (-not $SkipInstaller) { $hashTargets += Join-Path $installerRoot "RIOptiX-Setup-$version-x64.exe" }
$releaseHashes = Get-FileHash -Algorithm SHA256 $hashTargets
$releaseHashes | ForEach-Object {
    $relativePath = $_.Path.Substring($repoRoot.TrimEnd('\').Length).TrimStart('\').Replace('\','/')
    "$($_.Hash) *$relativePath"
} | Set-Content -LiteralPath (Join-Path $repoRoot 'dist\RELEASE_SHA256.txt') -Encoding ASCII
$releaseHashes | Format-Table Path,Hash -AutoSize
