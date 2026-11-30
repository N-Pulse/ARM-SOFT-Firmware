/* Standalone flash check for the V3 board's PB10 addressable LED chain. */
#include "status_leds_codec.h"
#include "stm32g4xx_ll_gpio.h"

enum { CLOCK_HZ = 80000000, LED_BAUD = 4000000, BLINK_MS = 500 };

/* Required by the shared startup file for unexpected exceptions. */
void N_PULSE_FatalUnhandledIRQ(void)
{
    for (;;) {}
}

static void init_led_output(void)
{
    /* After reset, HSI16 feeds the system clock and the bus dividers are 1.
     * HSI16 / 2 * 20 / 2 gives 80 MHz for the core and USART3 (APB1). */
    MODIFY_REG(FLASH->ACR, FLASH_ACR_LATENCY, FLASH_ACR_LATENCY_2WS);
    while ((FLASH->ACR & FLASH_ACR_LATENCY) != FLASH_ACR_LATENCY_2WS) {}

    RCC->PLLCFGR = RCC_PLLCFGR_PLLSRC_HSI | (1U << RCC_PLLCFGR_PLLM_Pos) |
                   (20U << RCC_PLLCFGR_PLLN_Pos) | RCC_PLLCFGR_PLLREN;
    RCC->CR |= RCC_CR_PLLON;
    while (!(RCC->CR & RCC_CR_PLLRDY)) {}
    MODIFY_REG(RCC->CFGR, RCC_CFGR_SW, RCC_CFGR_SW_PLL);
    while ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_PLL) {}

    RCC->AHB2ENR |= RCC_AHB2ENR_GPIOBEN;
    RCC->APB1ENR1 |= RCC_APB1ENR1_USART3EN;
    (void)RCC->APB1ENR1;

    /* Inverted 4 Mbaud 8N1 leaves the LED data line low between frames. */
    USART3->BRR = CLOCK_HZ / LED_BAUD;
    USART3->CR2 = USART_CR2_TXINV;
    USART3->CR1 = USART_CR1_FIFOEN | USART_CR1_TE | USART_CR1_UE;
    while (!(USART3->ISR & USART_ISR_TEACK)) {}

    LL_GPIO_SetAFPin_8_15(GPIOB, LL_GPIO_PIN_10, LL_GPIO_AF_7);
    LL_GPIO_SetPinSpeed(GPIOB, LL_GPIO_PIN_10, LL_GPIO_SPEED_FREQ_HIGH);
    LL_GPIO_SetPinMode(GPIOB, LL_GPIO_PIN_10, LL_GPIO_MODE_ALTERNATE);
}

static void delay_ms(unsigned duration)
{
    SysTick->LOAD = CLOCK_HZ / 1000 - 1;
    SysTick->VAL = 0;
    SysTick->CTRL = SysTick_CTRL_CLKSOURCE_Msk | SysTick_CTRL_ENABLE_Msk;
    for (unsigned ms = 0; ms < duration; ++ms) {
        while (!(SysTick->CTRL & SysTick_CTRL_COUNTFLAG_Msk)) {}
    }
    SysTick->CTRL = 0;
}

static void set_leds(status_led_color_t color)
{
    status_led_color_t colors[STATUS_LED_COUNT];
    uint8_t frame[STATUS_LEDS_WIRE_BYTES];
    for (unsigned i = 0; i < STATUS_LED_COUNT; ++i) {
        colors[i] = color;
    }
    StatusLeds_Encode(colors, frame);

    for (unsigned i = 0; i < sizeof(frame); ++i) {
        while (!(USART3->ISR & USART_ISR_TXE_TXFNF)) {}
        USART3->TDR = frame[i];
    }
    while (!(USART3->ISR & USART_ISR_TC)) {}
}

int main(void)
{
    init_led_output();
    delay_ms(20); /* Allow LED power-up and the initial idle-low reset. */
    for (;;) {
        set_leds(STATUS_LED_GREEN);
        delay_ms(BLINK_MS);
        set_leds(STATUS_LED_OFF);
        delay_ms(BLINK_MS);
    }
}
