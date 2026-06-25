param(
    [switch]$SkipInstall,
    [switch]$SkipTests,
    [switch]$NoProxy,
    [string]$Proxy = ""
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

function Invoke-Checked {
    param(
        [string]$FilePath,
        [string[]]$Arguments
    )

    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed: $FilePath $($Arguments -join ' ')"
    }
}

Push-Location $RepoRoot
try {
    if ($NoProxy) {
        $env:NO_PROXY = "*"
        $env:no_proxy = "*"
    }
    if ($Proxy) {
        $env:HTTP_PROXY = $Proxy
        $env:HTTPS_PROXY = $Proxy
        $env:http_proxy = $Proxy
        $env:https_proxy = $Proxy
    }

    @'
import sys
if sys.version_info[:2] != (3, 8):
    raise SystemExit("PLAT Optics packaging requires Python 3.8.x, got {}".format(sys.version.split()[0]))
if sys.maxsize <= 2**32:
    raise SystemExit("PLAT Optics packaging requires 64-bit Python")
print("Python OK:", sys.version.split()[0])
'@ | & $Python -
    if ($LASTEXITCODE -ne 0) {
        throw "Python environment check failed"
    }

    if (-not $SkipInstall) {
        if (-not $NoProxy) {
            Write-Host "If pip reports ProxyError on this machine, rerun with -NoProxy or -Proxy http://127.0.0.1:7897."
        }
        $PipArgs = @()
        if ($Proxy) {
            $PipArgs += @("--proxy", $Proxy)
        }
        Invoke-Checked $Python (@("-m", "pip", "install") + $PipArgs + @("-U", "pip"))
        Invoke-Checked $Python (@("-m", "pip", "install") + $PipArgs + @("-U", "setuptools>=61", "wheel"))
        Invoke-Checked $Python (@("-m", "pip", "install") + $PipArgs + @("-e", ".[dev,packaging]"))
    }

    if (-not $SkipTests) {
        Invoke-Checked $Python @("-m", "pytest", "-q")
    }

    $PyInstallerWorkPath = Join-Path $env:TEMP "PLAT_Optics_pyinstaller_build"
    Invoke-Checked $Python @(
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--workpath",
        $PyInstallerWorkPath,
        "PLAT_Optics.spec"
    )

    $ExePath = Join-Path $RepoRoot "dist\PLAT_Optics\PLAT_Optics.exe"
    if (-not (Test-Path $ExePath)) {
        throw "Packaging finished without expected exe: $ExePath"
    }

    $MvsDllPath = Join-Path $RepoRoot "dist\PLAT_Optics\mvs\runtime\MvCameraControl.dll"
    $MvsImportPath = Join-Path $RepoRoot "dist\PLAT_Optics\mvs\MvImport\MvCameraControl_class.py"
    if (Test-Path $MvsDllPath) {
        Write-Host "Bundled MVS runtime: $MvsDllPath"
    }
    else {
        Write-Warning "MVS runtime was not bundled. Install MVS SDK/runtime before packaging if real MVS cameras are required."
    }
    if (Test-Path $MvsImportPath) {
        Write-Host "Bundled MVS Python import: $MvsImportPath"
    }
    else {
        Write-Warning "MVS Python import files were not bundled. Check MVCAM_COMMON_RUNENV before packaging."
    }

    $LauncherPath = Join-Path $RepoRoot "dist\start_plat_optics.bat"
    @('@echo off', 'set "APP_DIR=%~dp0PLAT_Optics"', 'start "" /D "%APP_DIR%" "%APP_DIR%\PLAT_Optics.exe"') | Set-Content -Path $LauncherPath -Encoding ASCII

    Write-Host "Build ready: $ExePath"
}
finally {
    Pop-Location
}
