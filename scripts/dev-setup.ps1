# Reproducible developer setup for Windows PowerShell 5.1 / PowerShell 7.
# Run from anywhere:   powershell -ExecutionPolicy Bypass -File scripts\dev-setup.ps1
# Options:             -SkipBrowser  (do not download Chrome)    -SkipTests  (do not run pytest at the end)
# ASCII only on purpose: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.
param([switch]$SkipBrowser, [switch]$SkipTests)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed with exit code ${LASTEXITCODE}: $Exe $($Arguments -join ' ')" }
}

$py = Join-Path (Get-Location) ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "== Creating virtual environment .venv"
    if (Get-Command py -ErrorAction SilentlyContinue) { Invoke-Checked "py" @("-3", "-m", "venv", ".venv") }
    else { Invoke-Checked "python" @("-m", "venv", ".venv") }
}

Write-Host "== Installing WTerm + test dependencies into .venv"
Invoke-Checked $py @("-m", "pip", "install", "--upgrade", "pip")
Invoke-Checked $py @("-m", "pip", "install", "-e", ".[dev]")

# npm.cmd (not 'npm'): the npm.ps1 shim is blocked by the default PowerShell execution policy on many machines.
Write-Host "== Installing the Node bridge packages (whatsapp\)"
Push-Location "whatsapp"
try {
    $env:PUPPETEER_SKIP_DOWNLOAD = "true"      # the browser is installed explicitly below, not via a postinstall script
    Invoke-Checked "npm.cmd" @("ci", "--no-fund")
    Remove-Item Env:\PUPPETEER_SKIP_DOWNLOAD
    if (-not $SkipBrowser) {
        Write-Host "== Installing Chrome for the bridge (about 150 MB)"
        Invoke-Checked "npm.cmd" @("run", "install-browser")
    }
}
finally { Pop-Location }

Write-Host "== Environment report"
Invoke-Checked $py @("-m", "wterm", "status")

if (-not $SkipTests) {
    Write-Host "== Running the test-suite"
    Invoke-Checked $py @("-m", "pytest")
}
Write-Host "Done. Use .\.venv\Scripts\python.exe -m wterm ...  (or activate the venv first)."
