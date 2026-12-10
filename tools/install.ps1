param(
    [string]$Source = (Join-Path $PSScriptRoot "..\dist"),
    [switch]$RegisterDss
)

$ErrorActionPreference = "Stop"
$installRoot = Join-Path $env:LOCALAPPDATA "Programs\PowerCopilot"
$desktop = [Environment]::GetFolderPath("Desktop")
$startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"

# PowerCopilot.spec produces a one-folder build (dist\PowerCopilot\PowerCopilot.exe).
# A leftover one-file build in the same folder must not shadow it.
$bundleExe = Join-Path $Source "PowerCopilot\PowerCopilot.exe"
$singleExe = Join-Path $Source "PowerCopilot.exe"
if (Test-Path $bundleExe) {
    $exe = Join-Path $installRoot "PowerCopilot\PowerCopilot.exe"
    if (Test-Path $singleExe) {
        Write-Warning "Ignoring stale one-file build at $singleExe (one-folder build is used)."
    }
} elseif (Test-Path $singleExe) {
    $exe = Join-Path $installRoot "PowerCopilot.exe"
} else {
    throw "Build not found in ${Source}: expected PowerCopilot\PowerCopilot.exe"
}
$exeDir = Split-Path $exe

New-Item -ItemType Directory -Force -Path $installRoot | Out-Null
Copy-Item (Join-Path $Source "*") $installRoot -Recurse -Force

$wsh = New-Object -ComObject WScript.Shell
foreach ($linkPath in @(
    (Join-Path $desktop "PowerCopilot.lnk"),
    (Join-Path $startMenu "PowerCopilot.lnk")
)) {
    $shortcut = $wsh.CreateShortcut($linkPath)
    $shortcut.TargetPath = $exe
    $shortcut.WorkingDirectory = $exeDir
    $shortcut.IconLocation = "$exe,0"
    $shortcut.Description = "OpenDSS PowerCopilot"
    $shortcut.Save()
}

if ($RegisterDss) {
    $openCommand = "`"$exe`" `"%1`""
    New-Item -Path "HKCU:\Software\Classes\Applications\PowerCopilot.exe\shell\open\command" -Force | Out-Null
    Set-ItemProperty -Path "HKCU:\Software\Classes\Applications\PowerCopilot.exe\shell\open\command" -Name '(default)' -Value $openCommand
    New-Item -Path "HKCU:\Software\Classes\.dss\OpenWithList\PowerCopilot.exe" -Force | Out-Null
}

Write-Host "Installed PowerCopilot to $installRoot"
Write-Host "Created Desktop and Start Menu shortcuts"
