"""Build the PALM/LITTLE firmware with the ARM GNU toolchain."""
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
WRIST = ROOT.parent / "wrist-bench"
OUT = ROOT / "build"
NAME = "palm-little-bench"


def main():
    compiler = shutil.which("arm-none-eabi-gcc")
    if not compiler:
        raise SystemExit("Installez ARM GNU et ajoutez arm-none-eabi-gcc au PATH.")
    cpu = ["-mcpu=cortex-m4", "-mfpu=fpv4-sp-d16", "-mfloat-abi=hard", "-mthumb"]
    drivers = WRIST / "vendor/Drivers"
    hal = drivers / "STM32G4xx_HAL_Driver"
    includes = [ROOT / "firmware", WRIST / "firmware", WRIST / "Core/Inc", hal / "Inc",
                drivers / "CMSIS/Include", drivers / "CMSIS/Device/ST/STM32G4xx/Include"]
    flags = [*cpu, "-DUSE_HAL_DRIVER", "-DSTM32G474xx", "-g3", "-Og", "-std=gnu11",
             "-include", str(ROOT / "firmware/pwm_config.h"),
             "-Wall", "-Wextra", "-Werror", "-ffunction-sections", "-fdata-sections",
             "--specs=nano.specs", *["-I" + str(path) for path in includes]]
    shared = ("bench_hw.c", "bench_encoder.c", "motor_pid.c")
    modules = ("hal hal_cortex hal_dma hal_dma_ex hal_exti hal_flash hal_flash_ex hal_flash_ramfunc "
               "hal_gpio hal_pwr hal_pwr_ex hal_rcc hal_rcc_ex hal_tim hal_tim_ex hal_uart hal_uart_ex")
    sources = sorted((ROOT / "firmware").glob("*.c"))
    sources += [WRIST / "firmware" / name for name in shared]
    sources += sorted(path for path in (WRIST / "Core/Src").glob("*.c") if path.name != "main.c")
    sources += [hal / "Src" / f"stm32g4xx_{name}.c" for name in modules.split()]
    sources += [WRIST / "Core/Startup/startup_stm32g474retx.s"]
    obj_dir = OUT / "obj"
    obj_dir.mkdir(parents=True, exist_ok=True)
    objects = []
    for source in sources:
        target = obj_dir / (source.stem + ".o")
        language = ["-x", "assembler-with-cpp"] if source.suffix == ".s" else []
        subprocess.run([compiler, *flags, *language, "-c", str(source), "-o", str(target)], check=True)
        objects.append(target)
    response = OUT / "objects.list"
    response.write_text("\n".join(f'"{path.as_posix()}"' for path in objects), encoding="utf-8")
    elf = OUT / f"{NAME}.elf"
    subprocess.run([compiler, *cpu, "-o", str(elf), "@" + str(response),
                    "-T" + str(WRIST / "STM32G474RETX_FLASH.ld"), "--specs=nosys.specs",
                    "--specs=nano.specs", "-Wl,--gc-sections", "-Wl,-u,_printf_float",
                    "-Wl,-Map=" + str(elf.with_suffix(".map")), "-static",
                    "-Wl,--start-group", "-lc", "-lm", "-Wl,--end-group"], check=True)
    compiler = Path(compiler)
    for suffix, output_format in ((".hex", "ihex"), (".bin", "binary")):
        objcopy = compiler.with_name("arm-none-eabi-objcopy" + compiler.suffix)
        subprocess.run([str(objcopy), "-O", output_format, str(elf), str(elf.with_suffix(suffix))], check=True)
    size = compiler.with_name("arm-none-eabi-size" + compiler.suffix)
    subprocess.run([str(size), str(elf)], check=True)
    print(elf)


if __name__ == "__main__":
    main()
