/* Standalone STM32G474 BLE link test. Reset clock: HSI16, undivided APB1. */
#include "stm32g4xx_ll_gpio.h"

enum { CLOCK_HZ = 16000000, BAUD = 115200, PERIOD_MS = 1000 };
static volatile uint32_t milliseconds;

void SysTick_Handler(void)
{
    ++milliseconds;
}

void N_PULSE_FatalUnhandledIRQ(void)
{
    for (;;) {}
}

static void init_board(void)
{
    RCC->AHB2ENR |= RCC_AHB2ENR_GPIOCEN | RCC_AHB2ENR_GPIODEN |
                    RCC_AHB2ENR_GPIOGEN;
    (void)RCC->AHB2ENR;

    /* Keep the external and internal motor drivers asleep. */
    LL_GPIO_ResetOutputPin(GPIOC, LL_GPIO_PIN_4);
    LL_GPIO_SetPinMode(GPIOC, LL_GPIO_PIN_4, LL_GPIO_MODE_OUTPUT);
    LL_GPIO_ResetOutputPin(GPIOG, LL_GPIO_PIN_0 | LL_GPIO_PIN_2 | LL_GPIO_PIN_4);
    LL_GPIO_SetPinMode(GPIOG, LL_GPIO_PIN_0, LL_GPIO_MODE_OUTPUT);
    LL_GPIO_SetPinMode(GPIOG, LL_GPIO_PIN_2, LL_GPIO_MODE_OUTPUT);
    LL_GPIO_SetPinMode(GPIOG, LL_GPIO_PIN_4, LL_GPIO_MODE_OUTPUT);

    /* Match the production BLE reset idle level (PG9 high). */
    LL_GPIO_SetOutputPin(GPIOG, LL_GPIO_PIN_9);
    LL_GPIO_SetPinMode(GPIOG, LL_GPIO_PIN_9, LL_GPIO_MODE_OUTPUT);

    RCC->CCIPR &= ~RCC_CCIPR_USART2SEL; /* PCLK1 */
    RCC->APB1ENR1 |= RCC_APB1ENR1_USART2EN;
    (void)RCC->APB1ENR1;
    LL_GPIO_SetAFPin_0_7(GPIOD, LL_GPIO_PIN_5, LL_GPIO_AF_7);
    LL_GPIO_SetAFPin_0_7(GPIOD, LL_GPIO_PIN_6, LL_GPIO_AF_7);
    LL_GPIO_SetPinPull(GPIOD, LL_GPIO_PIN_6, LL_GPIO_PULL_UP);
    LL_GPIO_SetPinMode(GPIOD, LL_GPIO_PIN_5, LL_GPIO_MODE_ALTERNATE);
    LL_GPIO_SetPinMode(GPIOD, LL_GPIO_PIN_6, LL_GPIO_MODE_ALTERNATE);

    USART2->BRR = (CLOCK_HZ + BAUD / 2) / BAUD;
    USART2->CR1 = USART_CR1_TE | USART_CR1_RE | USART_CR1_UE; /* 8N1 */
    SysTick_Config(CLOCK_HZ / 1000);
}

static void send_text(const char *text)
{
    while (*text) {
        while (!(USART2->ISR & USART_ISR_TXE_TXFNF)) {}
        USART2->TDR = (uint8_t)*text++;
    }
}

int main(void)
{
    static const char hex[] = "0123456789ABCDEF";
    uint32_t sequence = 0;
    uint32_t last_send = 0;

    init_board();
    for (;;) {
        uint32_t status = USART2->ISR;
        if (status & USART_ISR_RXNE_RXFNE) {
            uint8_t byte = (uint8_t)USART2->RDR;
            if (byte == '?' && !(status & (USART_ISR_FE | USART_ISR_NE))) {
                send_text("PONG\r\n");
            }
        }
        if (status & (USART_ISR_FE | USART_ISR_NE | USART_ISR_ORE)) {
            USART2->ICR = USART_ICR_FECF | USART_ICR_NECF | USART_ICR_ORECF;
        }

        uint32_t now = milliseconds;
        if (now - last_send >= PERIOD_MS) {
            char line[] = "N-PULSE USART2 BLE #00000000\r\n";
            uint32_t value = ++sequence;
            for (unsigned digit = 0; digit < 8; ++digit) {
                line[sizeof(line) - 4 - digit] = hex[value & 0xFU];
                value >>= 4;
            }
            last_send = now;
            send_text(line);
        }
    }
}
