$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    New-Item -ItemType Directory -Force build | Out-Null
    $flags = @('-mcpu=cortex-m4', '-mthumb', '-Os', '-g', '-std=c11', '-Wall', '-Wextra',
        '-Werror', '-ffunction-sections', '-fdata-sections', '-DSTM32G474xx',
        '-I../Drivers/CMSIS/Include', '-I../Drivers/CMSIS/Device/ST/STM32G4xx/Include',
        '-I../Drivers/STM32G4xx_HAL_Driver/Inc', '-T../STM32G474RETX_FLASH.ld',
        '--specs=nano.specs', '--specs=nosys.specs', '-Wl,--gc-sections')
    & arm-none-eabi-gcc @flags ../Core/Startup/startup_stm32g474retx.s ../Core/Src/system_stm32g4xx.c ../Core/Src/syscalls.c bench.c -o build/board-bench.elf
    if ($LASTEXITCODE -ne 0) { throw 'Echec de compilation du banc.' }
    & arm-none-eabi-size build/board-bench.elf
} finally {
    Pop-Location
}
