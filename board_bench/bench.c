/* Standalone STM32G474QET6 bench. Reset clock: HSI16, APB1/APB2 undivided. */
#include "stm32g4xx_ll_gpio.h"
#include <stdbool.h>
#include <string.h>

enum { CLOCK_HZ = 16000000, PERIOD_US = 1000, HIGH_US = 50, PULSE_MS = 200 };
typedef enum { IDLE, ARMED, RUNNING, FAULT } State;
static State state;
static volatile uint32_t ms;
static uint32_t armed_at;

void SysTick_Handler(void) { ++ms; }

static void output_low(GPIO_TypeDef *port, uint32_t pin)
{
    LL_GPIO_ResetOutputPin(port, pin);
    LL_GPIO_SetPinMode(port, pin, LL_GPIO_MODE_OUTPUT);
}

static bool fault_active(void)
{
    return !(GPIOD->IDR & LL_GPIO_PIN_10); /* Ext_FAULT, external pull-up on PCB */
}

static void stop_motor(void)
{
    LL_GPIO_ResetOutputPin(GPIOC, LL_GPIO_PIN_4); /* Ext_SLEEP */
    TIM15->BDTR = 0;
    TIM15->CR1 = TIM_CR1_OPM;
    state = IDLE;
}

/* Called by the repository startup vector for unhandled exceptions. */
void N_PULSE_FatalUnhandledIRQ(void)
{
    stop_motor();
    for (;;) {}
}

static void init_board(void)
{
    RCC->AHB2ENR |= RCC_AHB2ENR_GPIOCEN | RCC_AHB2ENR_GPIODEN | RCC_AHB2ENR_GPIOEEN |
                     RCC_AHB2ENR_GPIOFEN | RCC_AHB2ENR_GPIOGEN;
    RCC->APB1ENR1 |= RCC_APB1ENR1_UART4EN;
    RCC->APB2ENR |= RCC_APB2ENR_TIM15EN;
    (void)RCC->APB2ENR;
    output_low(GPIOC, LL_GPIO_PIN_4);
    output_low(GPIOG, LL_GPIO_PIN_0);
    output_low(GPIOG, LL_GPIO_PIN_2);
    output_low(GPIOG, LL_GPIO_PIN_4);
    /* The other external bridge (PWM8) shares Ext_SLEEP. */
    output_low(GPIOE, LL_GPIO_PIN_0);
    output_low(GPIOE, LL_GPIO_PIN_1);
    LL_GPIO_SetPinMode(GPIOD, LL_GPIO_PIN_10, LL_GPIO_MODE_INPUT);

    TIM15->CR1 = TIM_CR1_OPM;
    TIM15->PSC = CLOCK_HZ / 1000000 - 1;
    TIM15->ARR = PERIOD_US - 1;
    TIM15->RCR = PULSE_MS - 1; /* One update after 200 periods of 1 ms */
    /* PWM mode 2: inactive at CNT=0, including after one-pulse completion. */
    TIM15->CCMR1 = (7u << TIM_CCMR1_OC1M_Pos) | (7u << TIM_CCMR1_OC2M_Pos);
    TIM15->CCER = TIM_CCER_CC1E | TIM_CCER_CC2E;
    TIM15->CCR1 = TIM15->CCR2 = PERIOD_US;
    TIM15->EGR = TIM_EGR_UG;
    LL_GPIO_SetAFPin_8_15(GPIOF, LL_GPIO_PIN_9, LL_GPIO_AF_3);
    LL_GPIO_SetAFPin_8_15(GPIOF, LL_GPIO_PIN_10, LL_GPIO_AF_3);
    LL_GPIO_SetPinMode(GPIOF, LL_GPIO_PIN_9, LL_GPIO_MODE_ALTERNATE);
    LL_GPIO_SetPinMode(GPIOF, LL_GPIO_PIN_10, LL_GPIO_MODE_ALTERNATE);

    LL_GPIO_SetAFPin_8_15(GPIOC, LL_GPIO_PIN_10, LL_GPIO_AF_5);
    LL_GPIO_SetAFPin_8_15(GPIOC, LL_GPIO_PIN_11, LL_GPIO_AF_5);
    LL_GPIO_SetPinMode(GPIOC, LL_GPIO_PIN_10, LL_GPIO_MODE_ALTERNATE);
    LL_GPIO_SetPinMode(GPIOC, LL_GPIO_PIN_11, LL_GPIO_MODE_ALTERNATE);
    LL_GPIO_SetPinPull(GPIOC, LL_GPIO_PIN_11, LL_GPIO_PULL_UP);
    UART4->BRR = (CLOCK_HZ + 57600) / 115200;
    UART4->CR1 = USART_CR1_TE | USART_CR1_RE | USART_CR1_UE;
    SysTick_Config(CLOCK_HZ / 1000);
}

static void service_motor(void)
{
    if (fault_active()) {
        stop_motor();
        state = FAULT;
    } else if ((state == RUNNING && !(TIM15->CR1 & TIM_CR1_CEN)) ||
               (state == ARMED && ms - armed_at >= 5000)) {
        stop_motor();
    }
}

static const char *command(const char *line)
{
    service_motor();
    if (strcmp(line, "HELLO") == 0) {
        stop_motor();
        return "NPULSE-BENCH/1";
    }
    if (strcmp(line, "STOP") == 0) {
        stop_motor();
        service_motor();
    } else if (strcmp(line, "ARM") == 0 && state == IDLE) {
        armed_at = ms;
        state = ARMED;
    } else if (state == ARMED && (strcmp(line, "FWD") == 0 || strcmp(line, "REV") == 0)) {
        /* Establish two low inputs before waking the bridge. */
        TIM15->CCR1 = line[0] == 'F' ? PERIOD_US - HIGH_US : PERIOD_US;
        TIM15->CCR2 = line[0] == 'R' ? PERIOD_US - HIGH_US : PERIOD_US;
        TIM15->EGR = TIM_EGR_UG;
        TIM15->BDTR = TIM_BDTR_MOE;
        LL_GPIO_SetOutputPin(GPIOC, LL_GPIO_PIN_4);
        uint32_t wake = ms;
        while (ms - wake < 3) {
            if (fault_active()) {
                stop_motor();
                state = FAULT;
                return "FAULT";
            }
        }
        TIM15->CR1 = TIM_CR1_OPM | TIM_CR1_CEN;
        state = RUNNING;
    } else if (strcmp(line, "STATUS") != 0) {
        stop_motor();
        return "REFUSED";
    }
    static const char *const names[] = {"IDLE", "ARMED", "RUNNING", "FAULT"};
    return names[state];
}

static void reply(const char *s)
{
    while (*s) {
        while (!(UART4->ISR & USART_ISR_TXE)) service_motor();
        UART4->TDR = (unsigned char)*s++;
    }
    while (!(UART4->ISR & USART_ISR_TXE)) service_motor();
    UART4->TDR = '\n';
}

int main(void)
{
    init_board();
    char line[16];
    unsigned used = 0;
    bool discard = false;
    for (;;) {
        service_motor();
        uint32_t flags = UART4->ISR;
        if (flags & (USART_ISR_ORE | USART_ISR_FE | USART_ISR_NE)) {
            stop_motor();
            discard = true;
            UART4->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NECF;
        }
        if (!(flags & USART_ISR_RXNE)) continue;
        char c = (char)UART4->RDR;
        if (c == '\n') {
            line[used] = 0;
            reply(discard ? "REFUSED" : command(line));
            used = 0;
            discard = false;
        } else if (c == '\r') {
            /* Accept terminal CRLF. */
        } else if (c < 'A' || c > 'Z' || used >= sizeof(line) - 1) {
            stop_motor();
            discard = true;
        } else if (!discard) {
            line[used++] = c;
        }
    }
}
