"""Controllers for the embedded-controller hook of swis.simulate_season (p["ctrl_impl"]).

FloatCtrl  - floating-point reference implementation of S3, S4p (fusion="orig") and S4 (fusion="fixed")
KernelCtrl - the compiled integer kernel (firmware/bswis_ctrl.c) via ctypes (software-in-the-loop)
PairCtrl   - drives the loop with one controller and evaluates the other on identical inputs (open loop)

The hook receives a dict d with: s4, pwsi, thr, raw, nxt_m3, tank_m3, fc, stage, theta, fcap, zr, etc, A, ea,
bio_sd, sms_sd and returns the net depth to request (mm).
"""
from __future__ import annotations

import ctypes
import os
import subprocess

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW = os.path.join(ROOT, "firmware")
LIB = os.path.join(ROOT, "build", "libbswis_host.so")
FIELDS = ("ctrl", "stage", "pwsi_q12", "raw_e", "etc", "theta_q15", "theta_fc_q15", "zr_mm", "sig_theta_q15",
          "fc_flag", "tank_l", "pvnext_l", "area_m2", "ea_q15")
NF = len(FIELDS)


def build(force=False):
    os.makedirs(os.path.dirname(LIB), exist_ok=True)
    srcs = [os.path.join(FW, "bswis_ctrl.c"), os.path.join(FW, "bswis_batch.c")]
    if force or not os.path.exists(LIB) or any(os.path.getmtime(s) > os.path.getmtime(LIB) for s in srcs):
        subprocess.check_call(["gcc", "-O2", "-std=c99", "-Wall", "-Wextra", "-shared", "-fPIC", "-o", LIB] + srcs)
    return LIB


class _In(ctypes.Structure):
    _fields_ = [(f, ctypes.c_int32) for f in FIELDS]


_lib = None


def lib():
    global _lib
    if _lib is None:
        _lib = ctypes.CDLL(build())
        _lib.bswis_decide.argtypes = [ctypes.POINTER(_In)]
        _lib.bswis_decide.restype = ctypes.c_int32
        _lib.bswis_decide_batch.argtypes = [ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p]
    return _lib


def decide_batch(a: np.ndarray) -> np.ndarray:
    a = np.ascontiguousarray(a, dtype=np.int32)
    out = np.zeros(len(a), dtype=np.int32)
    lib().bswis_decide_batch(len(a), a.ctypes.data, out.ctypes.data)
    return out


def ctrl_code(d, fusion):
    return 3 if not d["s4"] else (4 if fusion == "orig" else 5)


def quantise(d, fusion) -> tuple:
    """Fixed-point encoding of the hook inputs (the values the firmware would receive)."""
    return (ctrl_code(d, fusion), int(d["stage"]),
            int(min(max(round(d["pwsi"] * 4096), 0), 32767)),
            int(round(d["raw"] * 100)), int(round(d["etc"] * 100)),
            int(min(max(round(d["theta"] * 32768), -32768), 32767)), int(round(d["fcap"] * 32768)),
            int(round(d["zr"] * 1000)), int(round(d["sms_sd"] * 32768)), int(bool(d["fc"])),
            int(min(round(d["tank_m3"] * 1000), 2_000_000_000)), int(min(round(d["nxt_m3"] * 1000), 2_000_000_000)),
            int(round(d["A"])), int(round(d["ea"] * 32768)))


class FloatCtrl:
    def __init__(self, fusion="orig"):
        self.fusion = fusion

    def __call__(self, d):
        pw, thr, raw = d["pwsi"], d["thr"], d["raw"]
        db = pw * raw
        if not d["s4"]:
            return db if pw >= thr else 0.0
        tolerant = d["stage"] in (0, 3)
        ds = max(0.0, (d["fcap"] - d["theta"]) * 1000 * d["zr"]) + d["etc"]
        vs = (d["sms_sd"] * 1000 * d["zr"]) ** 2
        mm2m3 = d["A"] / 1000.0
        if self.fusion == "orig":
            trig = pw >= thr
            if (not trig) and pw >= thr - 0.25 and d["nxt_m3"] + d["tank_m3"] < db / d["ea"] * mm2m3:
                trig = True
            if trig and d["fc"] and tolerant and pw < thr + 0.2:
                trig = False
            if not trig:
                return 0.0
            vb = (d["bio_sd"] * db) ** 2 + (0.05 * db) ** 2 + 1e-6
            return (db / vb + ds / vs) / (1 / vb + 1 / vs)
        vb = (d["bio_sd"] ** 2 + 0.05 ** 2) * raw ** 2
        df = (db * vs + ds * vb) / (vb + vs)
        trig = df >= thr * raw
        if (not trig) and df >= (thr - 0.25) * raw and d["nxt_m3"] + d["tank_m3"] < df / d["ea"] * mm2m3:
            trig = True
        if trig and d["fc"] and tolerant and df < (thr + 0.2) * raw:
            trig = False
        return df if trig else 0.0


class KernelCtrl:
    def __init__(self, fusion="orig", record=None):
        self.fusion = fusion
        self.record = record
        self._s = _In()
        lib()

    def __call__(self, d):
        v = quantise(d, self.fusion)
        for f, x in zip(FIELDS, v):
            setattr(self._s, f, x)
        if self.record is not None:
            self.record.append(v)
        return lib().bswis_decide(ctypes.byref(self._s)) / 100.0


class PairCtrl:
    """Open-loop SIL: `drive` sets the trajectory; `other` is evaluated on the same inputs every day."""

    def __init__(self, drive, other, log):
        self.drive, self.other, self.log = drive, other, log

    def __call__(self, d):
        a = self.drive(d)
        b = self.other(d)
        self.log.append((a, b))
        return a
