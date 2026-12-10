#include "main.h"
#include "bench_hw.h"
#include "pair.h"
#include "protocol.h"
#include "wrist_config.h"

int main(void)
{
    BenchHW_Init();
    uint32_t last_control = HAL_GetTick(), last_led = last_control;
    Pair_Init(last_control);
    for (;;) {
        uint32_t now = HAL_GetTick();
        if (now - last_control >= WRIST_CONTROL_MS) {
            last_control = now;
            Pair_Update(now);
        }
        uint8_t byte;
        for (unsigned i = 0; i < 64 && BenchHW_ReadByte(&byte); ++i)
            PairProtocol_Byte(byte, HAL_GetTick());
        PairProtocol_Service(HAL_GetTick());
        if (now - last_led >= 500U) {
            last_led = now;
            HAL_GPIO_TogglePin(GPIOA, GPIO_PIN_5);
        }
        __WFI();
    }
}

void Error_Handler(void) { BenchHW_Fatal(); }
