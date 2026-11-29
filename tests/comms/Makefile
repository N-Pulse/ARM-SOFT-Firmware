# Standalone BLE smoke-test firmware. Run with make -C tests/comms.
TOOLCHAIN_PREFIX ?= arm-none-eabi-
CC := $(TOOLCHAIN_PREFIX)gcc

ROOT := ../..
ELF := usart2_ble_smoke.elf
CMSIS := $(ROOT)/Drivers/CMSIS
SOURCES := usart2_ble_smoke.c $(ROOT)/Core/Startup/startup_stm32g474retx.s \
           $(ROOT)/Core/Src/system_stm32g4xx.c $(ROOT)/Core/Src/syscalls.c
LINKER_SCRIPT := $(ROOT)/STM32G474RETX_FLASH.ld

CPPFLAGS += -DSTM32G474xx -I$(CMSIS)/Include \
            -I$(CMSIS)/Device/ST/STM32G4xx/Include \
            -I$(ROOT)/Drivers/STM32G4xx_HAL_Driver/Inc
CFLAGS += -std=c11 -Os -g -Wall -Wextra -Werror -ffunction-sections -fdata-sections
LDFLAGS += --specs=nano.specs --specs=nosys.specs -Wl,--gc-sections

.PHONY: all
all: $(ELF)

$(ELF): $(SOURCES) $(LINKER_SCRIPT) Makefile
	$(CC) -mcpu=cortex-m4 -mthumb $(CPPFLAGS) $(CFLAGS) $(SOURCES) \
	    -T$(LINKER_SCRIPT) $(LDFLAGS) -o "$@"
