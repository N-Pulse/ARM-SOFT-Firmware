param(
    [Parameter(Mandatory=$true)][ValidatePattern('^[A-Za-z0-9]+$')][string]$SerialNumber,
    [string]$ProgrammerPath = 'C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe',
    [switch]$DryRun,
    [switch]$SlowSwd,
    [switch]$UnderReset
)
$ErrorActionPreference = 'Stop'
$image = Join-Path $PSScriptRoot 'build\palm-little-bench.elf'
if (-not (Test-Path -LiteralPath $image)) { throw 'Lancez .\build.ps1 avant le flash.' }
$arguments = @('-c', 'port=SWD', "sn=$SerialNumber")
if ($UnderReset) {
    $arguments += @('mode=UR', 'reset=HWrst', 'freq=50')
} elseif ($SlowSwd) {
    $arguments += @('mode=HOTPLUG', 'freq=50')
}
$arguments += @('-w', $image, '-v', '-rst')
if ($DryRun) { Write-Output $ProgrammerPath; Write-Output $arguments; return }
& $ProgrammerPath @arguments
if ($LASTEXITCODE -ne 0) { throw "Programmation PALM/LITTLE : erreur $LASTEXITCODE." }
