/*
 * Raspberry Pi Pico (RP2040, dual Cortex-M0+) port. Host link: USB CDC serial (stdio_usb).
 * Marker: GP2 (pin 4). Cycle counter: SysTick on the processor clock. Code runs from RAM (copy_to_ram)
 * so cycle counts are not affected by XIP flash cache misses.
 *
 * Note: the Pico board's regulator and the RP2040's leakage keep sleep current in the milliampere range,
 * so use this port for decisions and cycle counts; use the STM32L0 port for low-power current figures.
 */
#include <stdio.h>

#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "hardware/structs/systick.h"
#include "hardware/sync.h"
#include "pico/stdlib.h"
#include "../hil_port.h"

#define MARKER_PIN 2
static uint32_t irq_state;

void port_init(void)
{
    stdio_usb_init();
    stdio_set_translate_crlf(&stdio_usb, false);
    gpio_init(MARKER_PIN);
    gpio_set_dir(MARKER_PIN, GPIO_OUT);
    gpio_put(MARKER_PIN, 0);
    systick_hw->rvr = 0x00FFFFFF;
    systick_hw->cvr = 0;
    systick_hw->csr = 0x5;              /* enable, processor clock, no interrupt */
    while (!stdio_usb_connected())
        sleep_ms(10);
}

int port_getc(void) { return getchar(); }

void port_write(const uint8_t *p, uint32_t n)
{
    fwrite(p, 1, n, stdout);
}

void port_flush(void) { fflush(stdout); }
void port_marker(int on) { gpio_put(MARKER_PIN, on != 0); }
uint32_t port_cycles(void) { return (0x00FFFFFF - systick_hw->cvr) & 0x00FFFFFF; }   /* SysTick counts down */
uint32_t port_cycles_mask(void) { return 0x00FFFFFF; }
uint32_t port_us(void) { return time_us_32(); }
uint32_t port_core_hz(void) { return clock_get_hz(clk_sys); }
void port_irq_off(void) { irq_state = save_and_disable_interrupts(); }
void port_irq_on(void) { restore_interrupts(irq_state); }

uint32_t port_sleep_ms(uint32_t ms)
{
    /* WFE-based sleep keeps USB alive; it is not a low-power state on the Pico board */
    uint32_t t0 = time_us_32();
    sleep_ms(ms);
    return (time_us_32() - t0) / 1000u;
}

const char *port_name(void) { return "RP2040 Raspberry Pi Pico (Cortex-M0+)"; }
const char *port_sleep_name(void) { return "sleep_ms (WFE, USB on)"; }
