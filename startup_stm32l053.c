/* Minimal startup for STM32L053R8: vector table, .data/.bss init, jump to main. */
#include <stdint.h>

extern uint32_t _sidata, _sdata, _edata, _sbss, _ebss, _estack;
extern int main(void);
void LPTIM1_IRQHandler(void);

void Reset_Handler(void)
{
    uint32_t *s = &_sidata, *d = &_sdata;
    while (d < &_edata)
        *d++ = *s++;
    for (d = &_sbss; d < &_ebss;)
        *d++ = 0;
    main();
    for (;;)
        ;
}

void Default_Handler(void)
{
    for (;;)
        ;
}

/* 16 system vectors + 32 device interrupts; only LPTIM1 (IRQ 13) is used */
__attribute__((section(".isr_vector"), used)) void (*const vectors[16 + 32])(void) = {
    (void (*)(void))(&_estack), Reset_Handler, Default_Handler, Default_Handler,
    [11] = Default_Handler, [14] = Default_Handler, [15] = Default_Handler,
    [16 + 13] = LPTIM1_IRQHandler,
};
