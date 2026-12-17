/*
 * bswis_ctrl.c - integer-only decision kernel. See bswis_ctrl.h for controllers and number formats.
 */
#include "bswis_ctrl.h"

#define THR_HI_Q12      5120    /* 1.25: initial and late stages (regulated deficit) */
#define THR_LO_Q12      3482    /* 0.85: development and mid-season                  */
#define ANTICIP_Q12     1024    /* 0.25 */
#define RAINSKIP_Q12     819    /* 0.20 */
#define SIGB2_Q15        410    /* 0.10^2 + 0.05^2 = 0.0125 */

static int32_t mul_q12(int32_t a_q12, int32_t b)
{
    /* (a * b + 2^11) >> 12, 64-bit intermediate, round half up (Eq. 5) */
    return (int32_t)(((int64_t)a_q12 * (int64_t)b + 2048) >> 12);
}

/* gross volume needed for a net depth d (0.01 mm) exceeds tank + tomorrow's PV volume? */
static int short_tomorrow(int32_t d, const bswis_in_t *in)
{
    /* d[0.01 mm] * A[m2] / 100 / ea  >  (tank + pv)[L]   <=>   d * A * 2^15  >  (tank + pv) * ea_q15 * 100 */
    int64_t need = (int64_t)d * in->area_m2 * 32768;
    int64_t have = ((int64_t)in->tank_l + in->pvnext_l) * in->ea_q15 * 100;
    return need > have;
}

int32_t bswis_decide(const bswis_in_t *in)
{
    const int32_t thr = (in->stage == 1 || in->stage == 2) ? THR_LO_Q12 : THR_HI_Q12;
    const int32_t raw = in->raw_e;
    const int32_t db = mul_q12(in->pwsi_q12, raw);                 /* biosensor depletion estimate */
    const int tolerant = (in->stage == 0 || in->stage == 3);

    if (in->ctrl == BSWIS_S3)
        return (in->pwsi_q12 >= thr) ? db : 0;

    /* soil-probe estimate advanced to the end of the day */
    int32_t dtheta = in->theta_fc_q15 - in->theta_q15;
    int32_t ds = (int32_t)(((int64_t)dtheta * in->zr_mm * 100 + 16384) >> 15);
    if (ds < 0)
        ds = 0;
    ds += in->etc;
    int32_t ss = (int32_t)(((int64_t)in->sig_theta_q15 * in->zr_mm * 100 + 16384) >> 15);
    int64_t vs = (int64_t)ss * ss;                                  /* (0.01 mm)^2 */

    if (in->ctrl == BSWIS_S4) {
        /* S4p: biosensor triggers, fused depth with v_b ~ db^2 */
        int trig = in->pwsi_q12 >= thr;
        if (!trig && in->pwsi_q12 >= thr - ANTICIP_Q12 && short_tomorrow(db, in))
            trig = 1;
        if (trig && in->fc_flag && tolerant && in->pwsi_q12 < thr + RAINSKIP_Q12)
            trig = 0;
        if (!trig)
            return 0;
        int64_t vb = (((int64_t)SIGB2_Q15 * db * db) >> 15) + 1;
        int64_t den = vb + vs;
        return (int32_t)(((int64_t)db * vs + (int64_t)ds * vb + den / 2) / den);
    }

    /* BSWIS_S4F (S4): fixed weights, decision on the fused estimate */
    int64_t vb = (((int64_t)SIGB2_Q15 * raw * raw) >> 15) + 1;
    int64_t den = vb + vs;
    int32_t df = (int32_t)(((int64_t)db * vs + (int64_t)ds * vb + den / 2) / den);
    int32_t t_trig = mul_q12(thr, raw);
    int trig = df >= t_trig;
    if (!trig && df >= mul_q12(thr - ANTICIP_Q12, raw) && short_tomorrow(df, in))
        trig = 1;
    if (trig && in->fc_flag && tolerant && df < mul_q12(thr + RAINSKIP_Q12, raw))
        trig = 0;
    return trig ? df : 0;
}
