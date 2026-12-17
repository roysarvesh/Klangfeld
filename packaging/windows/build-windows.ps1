param(
  [string]$Version = "3.0.0"
)
$ErrorActionPreference = "Stop"
$Version = $Version.TrimStart("v")
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Dist = Join-Path $Root "dist"
$Stage = Join-Path $Dist "Klangfeld-$Version-windows-x64"

if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

Copy-Item -Recurse -Force (Join-Path $Root "klangfeld") (Join-Path $Stage "klangfeld")
Copy-Item -Recurse -Force (Join-Path $Root "electron") (Join-Path $Stage "ui")
Copy-Item -Force (Join-Path $Root "packaging\windows\install-task.ps1") (Join-Path $Stage "install-task.ps1")

Set-Content -Path (Join-Path $Stage "klangfeld-d.bat") -Value "@echo off`r`nset PYTHONPATH=%~dp0;%PYTHONPATH%`r`npython -m klangfeld.daemon %*`r`n"
Set-Content -Path (Join-Path $Stage "klangfeld-ctl.bat") -Value "@echo off`r`nset PYTHONPATH=%~dp0;%PYTHONPATH%`r`npython -m klangfeld.cli %*`r`n"

$ZipVersioned = Join-Path $Dist "Klangfeld-$Version-windows-x64.zip"
$ZipLatest = Join-Path $Dist "klangfeld-windows-x64.zip"
if (Test-Path $ZipVersioned) { Remove-Item -Force $ZipVersioned }
Compress-Archive -Path "$Stage\*" -DestinationPath $ZipVersioned
Copy-Item -Force $ZipVersioned $ZipLatest
Write-Host "Built $ZipVersioned"
