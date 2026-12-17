/*
 * hil_core.c - hardware-in-the-loop target for the bswis decision kernel.
 *
 * The host replays recorded kernel inputs over a serial link; the target runs bswis_decide() on each,
 * measures the cycles it took with interrupts off, and returns the result. Extra commands hold the CPU
 * in well-defined states (kernel loop, active idle, sleep) with a marker GPIO so that current can be
 * measured with a power analyser or a multimeter.
 *
 * Frame, host -> target:  A5 5A | cmd u8 | len u16 LE | payload[len] | crc16 LE
 * Frame, target -> host:  5A A5 | status u8 | len u16 LE | payload[len] | crc16 LE
 * crc16 = CRC-16/CCITT-FALSE over cmd/status, len and payload.
 *
 * Commands
 *   'I'  info                      -> u16 proto, u16 sizeof(bswis_in_t), u32 core_hz, u32 cycle_overhead,
 *                                     char[48] port, char[48] compiler, char[32] sleep mode
 *   'D'  k x bswis_in_t (k <= 32)  -> k x { i32 result, u32 cycles }
 *   'L'  bswis_in_t, u32 n         -> u32 elapsed_us, u32 n, i32 result      (marker high while looping)
 *   'A'  u32 ms                    -> u32 elapsed_us                        (marker high, CPU busy, no kernel)
 *   'S'  u32 ms                    -> u32 slept_ms                          (marker low, low-power sleep)
 */
#include <stddef.h>
#include <string.h>

#include "bswis_ctrl.h"
#include "hil_port.h"

#define PROTO_VERSION 1
#define MAX_BATCH 32
#define MAX_PAYLOAD (MAX_BATCH * (uint32_t)sizeof(bswis_in_t))

#ifndef HIL_COMPILER
#if defined(__clang__)
#define HIL_COMPILER "clang " __clang_version__
#elif defined(__GNUC__)
#define HIL_COMPILER "gcc " __VERSION__
#else
#define HIL_COMPILER "unknown"
#endif
#endif

static uint8_t rx[MAX_PAYLOAD + 8];
static uint8_t tx[MAX_BATCH * 8 + 160];
static uint32_t overhead;
static volatile int32_t sink;

static uint16_t crc16(const uint8_t *p, uint32_t n, uint16_t c)
{
    while (n--) {
        c ^= (uint16_t)(*p++) << 8;
        for (int i = 0; i < 8; i++)
            c = (c & 0x8000) ? (uint16_t)((c << 1) ^ 0x1021) : (uint16_t)(c << 1);
    }
    return c;
}

static void put_u32(uint8_t *p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static uint32_t get_u32(const uint8_t *p) { return p[0] | (p[1] << 8) | (p[2] << 16) | ((uint32_t)p[3] << 24); }

static void reply(uint8_t status, const uint8_t *payload, uint16_t len)
{
    uint8_t h[5] = {0x5A, 0xA5, status, (uint8_t)len, (uint8_t)(len >> 8)};
    uint16_t c = crc16(h + 2, 3, 0xFFFF);
    c = crc16(payload, len, c);
    uint8_t t[2] = {(uint8_t)c, (uint8_t)(c >> 8)};
    port_write(h, 5);
    if (len)
        port_write(payload, len);
    port_write(t, 2);
    port_flush();
}

/* Measure one call with interrupts off. The counter delta is masked to its width. */
static int32_t timed_decide(const bswis_in_t *in, uint32_t *cycles)
{
    port_irq_off();
    uint32_t t0 = port_cycles();
    int32_t r = bswis_decide(in);
    uint32_t t1 = port_cycles();
    port_irq_on();
    uint32_t d = (t1 - t0) & port_cycles_mask();
    *cycles = d > overhead ? d - overhead : 0;
    return r;
}

/* Cost of two back-to-back counter reads, subtracted from every measurement. */
static void calibrate(void)
{
    uint32_t best = 0xFFFFFFFF;
    for (int i = 0; i < 64; i++) {
        port_irq_off();
        uint32_t t0 = port_cycles();
        uint32_t t1 = port_cycles();
        port_irq_on();
        uint32_t d = (t1 - t0) & port_cycles_mask();
        if (d < best)
            best = d;
    }
    overhead = best;
}

static void cmd_info(void)
{
    uint8_t *p = tx;
    memset(tx, 0, 140);
    p[0] = PROTO_VERSION; p[1] = 0;
    p[2] = (uint8_t)sizeof(bswis_in_t); p[3] = 0;
    put_u32(p + 4, port_core_hz());
    put_u32(p + 8, overhead);
    strncpy((char *)p + 12, port_name(), 47);
    strncpy((char *)p + 60, HIL_COMPILER, 47);
    strncpy((char *)p + 108, port_sleep_name(), 31);
    reply(0, tx, 140);
}

static void cmd_decide(uint16_t len)
{
    if (len % sizeof(bswis_in_t) || len / sizeof(bswis_in_t) > MAX_BATCH) {
        reply(2, NULL, 0);
        return;
    }
    uint32_t k = len / sizeof(bswis_in_t);
    bswis_in_t in;
    for (uint32_t i = 0; i < k; i++) {
        uint32_t cyc;
        memcpy(&in, rx + i * sizeof(bswis_in_t), sizeof in);   /* aligned copy */
        int32_t r = timed_decide(&in, &cyc);
        put_u32(tx + 8 * i, (uint32_t)r);
        put_u32(tx + 8 * i + 4, cyc);
    }
    reply(0, tx, (uint16_t)(8 * k));
}

static void cmd_loop(uint16_t len)
{
    if (len != sizeof(bswis_in_t) + 4) {
        reply(2, NULL, 0);
        return;
    }
    bswis_in_t in;
    memcpy(&in, rx, sizeof in);
    uint32_t n = get_u32(rx + sizeof in);
    int32_t r = 0;
    port_marker(1);
    uint32_t t0 = port_us();
    for (uint32_t i = 0; i < n; i++)
        r = bswis_decide(&in);
    uint32_t t1 = port_us();
    port_marker(0);
    sink = r;
    put_u32(tx, t1 - t0);
    put_u32(tx + 4, n);
    put_u32(tx + 8, (uint32_t)r);
    reply(0, tx, 12);
}

static void cmd_active(uint16_t len)
{
    if (len != 4) {
        reply(2, NULL, 0);
        return;
    }
    uint32_t ms = get_u32(rx);
    port_marker(1);
    uint32_t t0 = port_us();
    while ((uint32_t)(port_us() - t0) < ms * 1000u)
        ;
    uint32_t t1 = port_us();
    port_marker(0);
    put_u32(tx, t1 - t0);
    reply(0, tx, 4);
}

static void cmd_sleep(uint16_t len)
{
    if (len != 4) {
        reply(2, NULL, 0);
        return;
    }
    uint32_t ms = get_u32(rx);
    port_flush();
    port_marker(0);
    uint32_t slept = port_sleep_ms(ms);
    put_u32(tx, slept);
    reply(0, tx, 4);
}

int main(void)
{
    port_init();
    port_marker(0);
    calibrate();
    for (;;) {
        /* sync */
        if (port_getc() != 0xA5)
            continue;
        if (port_getc() != 0x5A)
            continue;
        uint8_t h[3];
        for (int i = 0; i < 3; i++)
            h[i] = (uint8_t)port_getc();
        uint16_t len = h[1] | (h[2] << 8);
        if (len > MAX_PAYLOAD) {
            reply(3, NULL, 0);
            continue;
        }
        for (uint32_t i = 0; i < len; i++)
            rx[i] = (uint8_t)port_getc();
        uint16_t c = (uint16_t)port_getc();
        c |= (uint16_t)(port_getc() << 8);
        uint16_t calc = crc16(rx, len, crc16(h, 3, 0xFFFF));
        if (c != calc) {
            reply(1, NULL, 0);
            continue;
        }
        switch (h[0]) {
        case 'I': cmd_info(); break;
        case 'D': cmd_decide(len); break;
        case 'L': cmd_loop(len); break;
        case 'A': cmd_active(len); break;
        case 'S': cmd_sleep(len); break;
        default: reply(4, NULL, 0); break;
        }
    }
}
