"""Regenerate the exact kernel input vectors recorded in the paper's software-in-the-loop run and save them for
hardware-in-the-loop replay, with the expected outputs and emulator-predicted cycle counts.

    python hil/host/export_vectors.py            ->  hil/vectors/hil_vectors.npz, hil_vectors.bin, hil_vectors.csv

Vectors: seed 42, 10-bit sigma_e = 0.025 front-end, controllers S3, S4p and S4, three sites,
22 years, both crop seasons: 3 x 3 x 5,610 = 50,490 decisions, in the same order as experiments/run_all.py (block K).
"""
import os
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "bswis"))
sys.path.insert(0, os.path.join(ROOT, "firmware", "pil"))
import controllers as C  # noqa: E402
import swis  # noqa: E402

OUT = os.path.join(ROOT, "hil", "vectors")
DATA = os.path.join(ROOT, "data", "bswis")
KWP = {"Kano_NG": 0.8, "Tamale_GH": 1.3, "Makueni_KE": 1.3}
FE_MCU = dict(bio_add_sd=0.025, adc_lsb=4.0 / 1024, adc_fs=4.0)


def build_gcc_elf():
    """Cortex-M0+ image of the kernel built with arm-none-eabi-gcc -Os (the compiler of the board builds)."""
    b = os.path.join(ROOT, "build", "arm")
    os.makedirs(b, exist_ok=True)
    obj, elf = os.path.join(b, "bswis_ctrl_m0p_gcc.o"), os.path.join(b, "bswis_m0p_gcc.elf")
    fw = os.path.join(ROOT, "firmware")
    subprocess.check_call(["arm-none-eabi-gcc", "-mcpu=cortex-m0plus", "-mthumb", "-Os", "-std=c99", "-ffreestanding",
                           "-I" + fw, "-c", os.path.join(fw, "bswis_ctrl.c"), "-o", obj])
    libgcc = subprocess.check_output(["arm-none-eabi-gcc", "-mcpu=cortex-m0plus", "-mthumb", "-print-libgcc-file-name"]).decode().strip()
    subprocess.check_call(["arm-none-eabi-ld", "-T", os.path.join(fw, "pil", "link.ld"), "--gc-sections", "-o", elf, obj, libgcc])
    size = subprocess.check_output(["arm-none-eabi-size", obj]).decode().split("\n")[1].split()[0]
    return elf, int(size)


def main():
    os.makedirs(OUT, exist_ok=True)
    rec, ref, ctrl = [], [], []
    for c, (st, fusion) in (("S3", ("S3", "orig")), ("S4", ("S4", "orig")), ("S4F", ("S4", "fixed"))):
        for key in KWP:
            log = []
            p = dict(swis.DEFAULT, kwp=KWP[key], seed=42, fusion=fusion,
                     ctrl_impl=C.PairCtrl(C.FloatCtrl(fusion), C.KernelCtrl(fusion, record=rec), log), **FE_MCU)
            swis.simulate_site(key, p, strategies=[st], prep=swis.prepare_site(key, p, data_dir=DATA))
            ref += [a for a, _ in log]
            ctrl += [c] * len(log)
    vec = np.array(rec, dtype=np.int32)
    host = C.decide_batch(vec)
    print("vectors:", vec.shape)

    from emulate import M0PlusPIL
    subprocess.check_call(["bash", os.path.join(ROOT, "firmware", "pil", "build_arm.sh")], stdout=subprocess.DEVNULL)
    pred = {}
    for tag, elf in (("clang", os.path.join(ROOT, "build", "arm", "bswis_m0p.elf")), ("gcc", build_gcc_elf()[0])):
        pil = M0PlusPIL(elf)
        cyc = np.empty(len(vec), dtype=np.int32)
        bad = 0
        for j in range(len(vec)):
            r, _, tr = pil.decide(vec[j])
            bad += int(r != host[j])
            cyc[j] = pil.cycles(tr)
        pred[tag] = cyc
        print(f"emulated {tag}: mismatches {bad}, max cycles {cyc.max()}")
    np.savez_compressed(os.path.join(OUT, "hil_vectors.npz"), vectors=vec, expected=host, float_ref=np.array(ref),
                        ctrl=np.array(ctrl), fields=np.array(C.FIELDS), cycles_emul_clang=pred["clang"],
                        cycles_emul_gcc=pred["gcc"])
    vec.astype("<i4").tofile(os.path.join(OUT, "hil_vectors.bin"))
    with open(os.path.join(OUT, "hil_vectors.csv"), "w") as f:
        f.write("idx,ctrl_name," + ",".join(C.FIELDS) + ",expected_0p01mm,float_ref_mm,cycles_emul_clang,cycles_emul_gcc\n")
        for j in range(len(vec)):
            f.write(f"{j},{ctrl[j]}," + ",".join(str(int(x)) for x in vec[j]) +
                    f",{int(host[j])},{ref[j]:.6f},{pred['clang'][j]},{pred['gcc'][j]}\n")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
