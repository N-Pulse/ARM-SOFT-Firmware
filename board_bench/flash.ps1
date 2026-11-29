param(
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9]+$')][string]$SerialNumber,
    [string]$ProgrammerPath = 'C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe',
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'build.ps1')
$elf = (Resolve-Path (Join-Path $PSScriptRoot 'build/board-bench.elf')).Path
$arguments = @('-c', 'port=SWD', "sn=$SerialNumber", '-w', $elf, '-v', '-rst')
if ($DryRun) {
    Write-Host ('"{0}" {1}' -f $ProgrammerPath, (($arguments | ForEach-Object { '"{0}"' -f $_ }) -join ' '))
    return
}
& $ProgrammerPath @arguments
if ($LASTEXITCODE -ne 0) { throw "Echec de programmation ou de verification ($LASTEXITCODE)." }
