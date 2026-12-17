/*
 * STM32 Nucleo-L053R8 (STM32L053R8, Cortex-M0+) bare-metal port. Needs only the CMSIS device headers.
 *
 *   Clock      HSI16, 16 MHz, voltage range 1, 0 flash wait states (the paper's 16 MHz reference)
 *   Host link  USART2 PA2/PA3 -> ST-LINK virtual COM port, 115200 8N1 (HIL_BAUD to change)
 *   Marker     PA8 (Arduino D7). The user LED (PA5) is left off so it does not add current.
 *   Cycles     SysTick on the core clock (24 bit)
 *   Microsec.  TIM2 at 1 MHz, 16-bit, extended in software
 *   Sleep      Stop mode (ULP, regulator in low-power), woken by LPTIM1 clocked from LSI (~37 kHz)
 *
 * Current: remove jumper JP6 (IDD) on the Nucleo and connect the ammeter / power analyser across it.
 */
#include "stm32l0xx.h"
#include "../hil_port.h"

#ifndef HIL_BAUD
#define HIL_BAUD 115200u
#endif
#define CORE_HZ 16000000u

static volatile uint32_t us_hi;
static uint16_t us_last;

static void gpio_af(GPIO_TypeDef *g, int pin, int af)
{
    g->MODER = (g->MODER & ~(3u << (2 * pin))) | (2u << (2 * pin));
    if (pin < 8)
        g->AFR[0] = (g->AFR[0] & ~(0xFu << (4 * pin))) | ((uint32_t)af << (4 * pin));
    else
        g->AFR[1] = (g->AFR[1] & ~(0xFu << (4 * (pin - 8)))) | ((uint32_t)af << (4 * (pin - 8)));
}

static void clock_hsi16(void)
{
    RCC->APB1ENR |= RCC_APB1ENR_PWREN;
    PWR->CR = (PWR->CR & ~PWR_CR_VOS) | PWR_CR_VOS_0;           /* range 1 (1.8 V) */
    while (PWR->CSR & PWR_CSR_VOSF)
        ;
    RCC->CR |= RCC_CR_HSION;
    while (!(RCC->CR & RCC_CR_HSIRDY))
        ;
    FLASH->ACR &= ~FLASH_ACR_LATENCY;                           /* 0 WS up to 16 MHz in range 1 */
    RCC->CFGR = (RCC->CFGR & ~RCC_CFGR_SW) | RCC_CFGR_SW_HSI;
    while ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_HSI)
        ;
    RCC->CFGR |= RCC_CFGR_STOPWUCK;                             /* wake from Stop on HSI16 */
}

void port_init(void)
{
    clock_hsi16();
    RCC->IOPENR |= RCC_IOPENR_GPIOAEN;
    /* marker PA8 output low; LED PA5 output low */
    GPIOA->MODER = (GPIOA->MODER & ~(3u << 16)) | (1u << 16);
    GPIOA->MODER = (GPIOA->MODER & ~(3u << 10)) | (1u << 10);
    GPIOA->BSRR = (1u << (8 + 16)) | (1u << (5 + 16));
    /* USART2 */
    RCC->APB1ENR |= RCC_APB1ENR_USART2EN;
    gpio_af(GPIOA, 2, 4);
    gpio_af(GPIOA, 3, 4);
    USART2->BRR = (CORE_HZ + HIL_BAUD / 2) / HIL_BAUD;
    USART2->CR1 = USART_CR1_TE | USART_CR1_RE | USART_CR1_UE;
    /* TIM2 1 MHz free-running */
    RCC->APB1ENR |= RCC_APB1ENR_TIM2EN;
    TIM2->PSC = CORE_HZ / 1000000u - 1;
    TIM2->ARR = 0xFFFF;
    TIM2->EGR = TIM_EGR_UG;
    TIM2->CR1 = TIM_CR1_CEN;
    /* SysTick, core clock, no interrupt */
    SysTick->LOAD = 0x00FFFFFF;
    SysTick->VAL = 0;
    SysTick->CTRL = SysTick_CTRL_CLKSOURCE_Msk | SysTick_CTRL_ENABLE_Msk;
    /* LSI + LPTIM1 for timed Stop */
    RCC->CSR |= RCC_CSR_LSION;
    while (!(RCC->CSR & RCC_CSR_LSIRDY))
        ;
    RCC->CCIPR = (RCC->CCIPR & ~RCC_CCIPR_LPTIM1SEL) | RCC_CCIPR_LPTIM1SEL_0;   /* LSI */
    RCC->APB1ENR |= RCC_APB1ENR_LPTIM1EN;
    EXTI->IMR |= EXTI_IMR_IM29;                                 /* LPTIM1 wake-up line */
    NVIC_EnableIRQ(LPTIM1_IRQn);
}

int port_getc(void)
{
    while (!(USART2->ISR & USART_ISR_RXNE))
        if (USART2->ISR & USART_ISR_ORE)
            USART2->ICR = USART_ICR_ORECF;
    return (int)(USART2->RDR & 0xFF);
}

void port_write(const uint8_t *p, uint32_t n)
{
    while (n--) {
        while (!(USART2->ISR & USART_ISR_TXE))
            ;
        USART2->TDR = *p++;
    }
}

void port_flush(void)
{
    while (!(USART2->ISR & USART_ISR_TC))
        ;
}

void port_marker(int on) { GPIOA->BSRR = on ? (1u << 8) : (1u << (8 + 16)); }
uint32_t port_cycles(void) { return (0x00FFFFFF - SysTick->VAL) & 0x00FFFFFF; }
uint32_t port_cycles_mask(void) { return 0x00FFFFFF; }

uint32_t port_us(void)
{
    uint16_t now = (uint16_t)TIM2->CNT;
    if (now < us_last)
        us_hi += 0x10000u;
    us_last = now;
    return us_hi + now;          /* call at least every 65 ms (all callers poll far more often) */
}

uint32_t port_core_hz(void) { return CORE_HZ; }
void port_irq_off(void) { __disable_irq(); }
void port_irq_on(void) { __enable_irq(); }

void LPTIM1_IRQHandler(void)
{
    LPTIM1->ICR = LPTIM_ICR_ARRMCF;
}

uint32_t port_sleep_ms(uint32_t ms)
{
    uint32_t done = 0;
    while (done < ms) {
        uint32_t chunk = ms - done > 1700 ? 1700 : ms - done;   /* 16-bit ARR at ~37 kHz */
        LPTIM1->CR = LPTIM_CR_ENABLE;
        LPTIM1->IER = LPTIM_IER_ARRMIE;                         /* IER/ARR written while enabled */
        LPTIM1->ARR = (uint16_t)(chunk * 37u);
        while (!(LPTIM1->ISR & LPTIM_ISR_ARROK))
            ;
        LPTIM1->ICR = LPTIM_ICR_ARROKCF;
        LPTIM1->CR |= LPTIM_CR_SNGSTRT;
        PWR->CR |= PWR_CR_LPSDSR | PWR_CR_ULP | PWR_CR_CWUF;
        PWR->CR &= ~PWR_CR_PDDS;                                /* Stop, not Standby */
        SCB->SCR |= SCB_SCR_SLEEPDEEP_Msk;
        __DSB();
        __WFI();
        SCB->SCR &= ~SCB_SCR_SLEEPDEEP_Msk;
        LPTIM1->CR = 0;
        done += chunk;
    }
    /* back on HSI16 (STOPWUCK); the microsecond timer kept running only while awake */
    us_last = (uint16_t)TIM2->CNT;
    return done;
}

const char *port_name(void) { return "STM32L053R8 Nucleo-L053R8 (Cortex-M0+) 16MHz"; }
const char *port_sleep_name(void) { return "Stop+ULP, LPTIM1/LSI wake"; }
