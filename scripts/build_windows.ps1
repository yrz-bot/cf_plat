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

    Invoke-Checked $Python @("-m", "PyInstaller", "--noconfirm", "PLAT_Optics.spec")

    $ExePath = Join-Path $RepoRoot "dist\PLAT_Optics\PLAT_Optics.exe"
    if (-not (Test-Path $ExePath)) {
        throw "Packaging finished without expected exe: $ExePath"
    }
    Write-Host "Build ready: $ExePath"
}
finally {
    Pop-Location
}
