/*
 * Host simulator port: runs hil_core on a PC over stdin/stdout so the host replay script and the protocol
 * can be tested without a board (python hil/host/run_hil.py --port exec:hil/target/port_hostsim/hil_hostsim).
 * "Cycles" are CPU timestamp-counter ticks and have no meaning for the Cortex-M0+.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

#include "../hil_port.h"

static uint64_t ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}

void port_init(void) { setvbuf(stdout, NULL, _IOFBF, 1 << 16); }

int port_getc(void)
{
    int c = getchar();
    if (c == EOF)
        exit(0);
    return c;
}

void port_write(const uint8_t *p, uint32_t n) { fwrite(p, 1, n, stdout); }
void port_flush(void) { fflush(stdout); }
void port_marker(int on) { (void)on; }
uint32_t port_cycles(void) { return (uint32_t)ns(); }
uint32_t port_cycles_mask(void) { return 0xFFFFFFFFu; }
uint32_t port_us(void) { return (uint32_t)(ns() / 1000u); }
uint32_t port_core_hz(void) { return 1000000000u; }
void port_irq_off(void) {}
void port_irq_on(void) {}

uint32_t port_sleep_ms(uint32_t ms)
{
    struct timespec t = {ms / 1000, (long)(ms % 1000) * 1000000L};
    nanosleep(&t, NULL);
    return ms;
}

const char *port_name(void) { return "host simulator (not a target)"; }
const char *port_sleep_name(void) { return "nanosleep"; }
