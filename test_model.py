"""Check that the compiled integer kernel agrees with the floating-point reference controllers (S3, S4p, S4) on
identical inputs, except at threshold ties.   Run: python tests/test_model.py
"""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bswis"))
import controllers as C  # noqa: E402
import swis  # noqa: E402

DATA = os.path.join(ROOT, "data", "bswis")
for key, kwp in (("Kano_NG", 0.8), ("Tamale_GH", 1.3), ("Makueni_KE", 1.3)):
    for fusion, st, name in (("orig", "S3", "S3"), ("orig", "S4", "S4p"), ("fixed", "S4", "S4")):
        log = []
        p = dict(swis.DEFAULT, kwp=kwp, fusion=fusion, bio_add_sd=0.025, adc_lsb=4 / 1024, adc_fs=4.0,
                 ctrl_impl=C.PairCtrl(C.FloatCtrl(fusion), C.KernelCtrl(fusion), log))
        swis.simulate_site(key, p, strategies=[st], prep=swis.prepare_site(key, p, data_dir=DATA))
        x = np.array(log)
        both = (x[:, 0] > 0) & (x[:, 1] > 0)
        assert ((x[:, 0] > 0) != (x[:, 1] > 0)).mean() < 0.002, (key, name)
        assert np.abs(x[both, 0] - x[both, 1]).max() < 0.05, (key, name)
    print(key, "kernel vs float reference (S3, S4p, S4): OK")
