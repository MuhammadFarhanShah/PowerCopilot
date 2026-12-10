$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $projectRoot

$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Python environment not found: $python"
}

Write-Host "Building PowerCopilot..."
& $python -m PyInstaller --noconfirm --clean (Join-Path $projectRoot "PowerCopilot.spec")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$distribution = Join-Path $projectRoot "dist\PowerCopilot"
$sampleDir = Join-Path $distribution "circuits\13Bus"
New-Item -ItemType Directory -Force -Path $sampleDir | Out-Null
Copy-Item (Join-Path $projectRoot "circuits\13Bus\IEEE13Bus_combined.dss"),
          (Join-Path $projectRoot "circuits\13Bus\IEEE13Nodeckt.dss"),
          (Join-Path $projectRoot "circuits\13Bus\IEEELineCodes.DSS"),
          (Join-Path $projectRoot "circuits\13Bus\IEEE13Node_BusXY.csv") $sampleDir -Force

Write-Host "Installing updated executable..."
& (Join-Path $PSScriptRoot "install.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Installation failed with exit code $LASTEXITCODE"
}

Write-Host "Done. Launch PowerCopilot.exe from the Desktop shortcut."
