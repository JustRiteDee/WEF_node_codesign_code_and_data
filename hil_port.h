/*
 * hil_port.h - the small board-support interface the hardware-in-the-loop core needs.
 * Each port (RP2040, STM32L0, host simulator) implements these functions.
 */
#ifndef HIL_PORT_H
#define HIL_PORT_H

#include <stdint.h>

void     port_init(void);                   /* clocks, UART/USB, marker GPIO, cycle counter               */
int      port_getc(void);                   /* blocking read of one byte from the host link (0..255)      */
void     port_write(const uint8_t *p, uint32_t n); /* write bytes to the host link                         */
void     port_flush(void);                  /* make sure everything written has left the device            */
void     port_marker(int on);               /* drive the marker GPIO (scope / power-analyser trigger)      */
uint32_t port_cycles(void);                 /* free-running up-counter of CPU cycles (any width >= 24 bit) */
uint32_t port_cycles_mask(void);            /* counter width mask, e.g. 0x00FFFFFF for SysTick             */
uint32_t port_us(void);                     /* free-running microsecond counter (wraps at 2^32)            */
uint32_t port_core_hz(void);                /* CPU clock in Hz                                             */
void     port_irq_off(void);
void     port_irq_on(void);
uint32_t port_sleep_ms(uint32_t ms);        /* lowest-power sleep the port supports; returns ms slept      */
const char *port_name(void);                /* board / MCU description                                     */
const char *port_sleep_name(void);          /* description of the sleep mode used                          */

#endif
