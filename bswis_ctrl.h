/*
 * bswis_ctrl.h - integer-only irrigation decision kernel for the plant-bioelectronic solar irrigation node.
 *
 * Controllers
 *   BSWIS_S3   biosensor threshold rule
 *   BSWIS_S4   fusion controller S4p: biosensor-triggered, depth by inverse-variance fusion with v_b
 *              proportional to the biosensor depletion estimate
 *   BSWIS_S4F  fusion controller S4 (fixed weights): trigger, anticipation and rain skip act on the fused
 *              estimate, and v_b is independent of the reading (v_b = 0.0125 RAW_e^2)
 *
 * Number formats
 *   PWSI                 Q4.12  (1.0 == 4096)
 *   depths, ETc, RAW     int32, 0.01 mm
 *   volumes              int32, litres
 *   soil water content   Q1.15  (m3 m-3)
 *   rooting depth        int32, mm
 *   efficiency, sigma    Q1.15
 *
 * No floating point, no data or stack arrays, one 64-bit division (S4, S4F only).
 */
#ifndef BSWIS_CTRL_H
#define BSWIS_CTRL_H

#include <stdint.h>

#define BSWIS_S3  3
#define BSWIS_S4  4
#define BSWIS_S4F 5

typedef struct {
    int32_t ctrl;          /* BSWIS_S3, BSWIS_S4 or BSWIS_S4F                         */
    int32_t stage;         /* FAO-56 stage 0..3 (initial, development, mid, late)     */
    int32_t pwsi_q12;      /* measured plant water-status index after the ADC         */
    int32_t raw_e;         /* gateway estimate of readily available water, 0.01 mm    */
    int32_t etc;           /* today's crop ET, 0.01 mm                                */
    int32_t theta_q15;     /* soil-probe water content                                */
    int32_t theta_fc_q15;  /* field capacity                                          */
    int32_t zr_mm;         /* rooting depth, mm                                       */
    int32_t sig_theta_q15; /* soil-probe combined error SD                            */
    int32_t fc_flag;       /* 48-h rain forecast flag (>= 10 mm expected)             */
    int32_t tank_l;        /* water in the elevated tank, L                           */
    int32_t pvnext_l;      /* next-day PV-pumpable volume, L                          */
    int32_t area_m2;       /* irrigated area, m2                                      */
    int32_t ea_q15;        /* application efficiency                                  */
} bswis_in_t;

/* Returns the net depth to request today in 0.01 mm (0 = do not irrigate). */
int32_t bswis_decide(const bswis_in_t *in);

#endif
