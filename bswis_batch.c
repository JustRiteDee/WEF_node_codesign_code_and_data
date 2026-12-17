/* Host-only helper: evaluate the kernel over an array of inputs (used by bswis_fw.py). */
#include "bswis_ctrl.h"

void bswis_decide_batch(int32_t n, const bswis_in_t *in, int32_t *out)
{
    for (int32_t i = 0; i < n; i++)
        out[i] = bswis_decide(&in[i]);
}
