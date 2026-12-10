$ErrorActionPreference = 'Stop'
& python (Join-Path $PSScriptRoot 'tools\build.py')
if ($LASTEXITCODE -ne 0) { throw "Compilation PALM/LITTLE : erreur $LASTEXITCODE." }
