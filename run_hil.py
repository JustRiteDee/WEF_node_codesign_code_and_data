"""Hardware-in-the-loop replay and current logging for the bswis decision kernel.

Replays the 50,490 recorded input vectors (hil/vectors/hil_vectors.npz) on a Cortex-M0+ board, checks every
result bit for bit against the host build, records the cycles of every decision, and measures current in
three steady states (kernel loop, active idle, low-power sleep).

Examples
    python hil/host/run_hil.py --port /dev/ttyACM0 info
    python hil/host/run_hil.py --port COM5 replay
    python hil/host/run_hil.py --port /dev/ttyACM0 current --meter manual
    python hil/host/run_hil.py --port /dev/ttyACM0 current --meter ppk2 --ppk2-mode ampere
    python hil/host/run_hil.py --port /dev/ttyACM0 all --meter manual
    python hil/host/run_hil.py --port exec:hil/target/port_hostsim/hil_hostsim replay      # no board: protocol test

Every run writes hil/runs/<timestamp>_<board>/ with info.json, replay.csv, replay_summary.json, current.json,
summary.txt and cycles.png.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import struct
import subprocess
import sys
import threading
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VEC = os.path.join(ROOT, "hil", "vectors", "hil_vectors.npz")
NF = 14
INSZ = 4 * NF
BATCH = 32


# ------------------------------------------------------------------ transport
class Link:
    def __init__(self, port, baud, timeout):
        self.proc = None
        if port.startswith("exec:"):
            self.proc = subprocess.Popen([port[5:]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
            self._w, self._r = self.proc.stdin.write, self.proc.stdout.read
        else:
            import serial  # pyserial
            self.ser = serial.Serial(port, baudrate=baud, timeout=timeout)
            time.sleep(0.3)
            self.ser.reset_input_buffer()
            self._w, self._r = self.ser.write, self.ser.read

    def write(self, b):
        self._w(b)
        if self.proc:
            self.proc.stdin.flush()

    def read(self, n):
        buf = b""
        t0 = time.time()
        while len(buf) < n:
            chunk = self._r(n - len(buf))
            if chunk:
                buf += chunk
            elif time.time() - t0 > 30:
                raise TimeoutError(f"timeout: got {len(buf)} of {n} bytes")
        return buf

    def close(self):
        if self.proc:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        else:
            self.ser.close()


def crc16(data: bytes, c: int = 0xFFFF) -> int:
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c


def transact(link: Link, cmd: str, payload: bytes = b"") -> bytes:
    h = bytes([ord(cmd)]) + struct.pack("<H", len(payload))
    link.write(b"\xA5\x5A" + h + payload + struct.pack("<H", crc16(h + payload)))
    while True:                                     # resync on the reply header
        if link.read(1) == b"\x5A" and link.read(1) == b"\xA5":
            break
    st_len = link.read(3)
    n = struct.unpack("<H", st_len[1:])[0]
    body = link.read(n)
    crc = struct.unpack("<H", link.read(2))[0]
    if crc != crc16(st_len + body):
        raise IOError("reply CRC error")
    if st_len[0] != 0:
        raise IOError(f"target status {st_len[0]} for command {cmd}")
    return body


def info(link):
    b = transact(link, "I")
    s = lambda a, z: b[a:z].split(b"\0")[0].decode(errors="replace")
    d = dict(proto=b[0], sizeof_in=b[2], core_hz=struct.unpack("<I", b[4:8])[0], cycle_overhead=struct.unpack("<I", b[8:12])[0],
             board=s(12, 60), compiler=s(60, 108), sleep_mode=s(108, 140))
    if d["sizeof_in"] != INSZ:
        raise SystemExit(f"struct size mismatch: target {d['sizeof_in']} B, host {INSZ} B")
    return d


# ------------------------------------------------------------------ replay
def replay(link, out, start=0, limit=None, progress=True):
    z = np.load(VEC)
    V, E, ctrl = z["vectors"], z["expected"], z["ctrl"]
    ref, pc, pg = z["float_ref"], z["cycles_emul_clang"], z["cycles_emul_gcc"]
    n_end = len(V) if limit is None else min(len(V), start + limit)
    res = np.zeros(len(V), dtype=np.int64)
    cyc = np.zeros(len(V), dtype=np.int64)
    t0 = time.time()
    for a in range(start, n_end, BATCH):
        b = min(a + BATCH, n_end)
        body = transact(link, "D", V[a:b].astype("<i4").tobytes())
        arr = np.frombuffer(body, dtype="<i4").reshape(-1, 2)
        res[a:b] = arr[:, 0]
        cyc[a:b] = arr[:, 1].view("<u4")
        if progress and (a // BATCH) % 50 == 0:
            el = time.time() - t0
            done = b - start
            sys.stdout.write(f"\r  {done:,}/{n_end - start:,} vectors  {done / max(el, 1e-9):,.0f}/s  "
                             f"mismatches so far {int((res[start:b] != E[start:b]).sum())}   ")
            sys.stdout.flush()
    print()
    sl = slice(start, n_end)
    with open(os.path.join(out, "replay.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["idx", "ctrl", "result_board_0p01mm", "result_host_0p01mm", "match", "float_ref_mm", "cycles_board",
                    "cycles_emul_gcc", "cycles_emul_clang"])
        for j in range(start, n_end):
            w.writerow([j, ctrl[j], int(res[j]), int(E[j]), int(res[j] == E[j]), f"{ref[j]:.6f}", int(cyc[j]), int(pg[j]), int(pc[j])])
    summ = dict(n=int(n_end - start), mismatches=int((res[sl] != E[sl]).sum()), seconds=round(time.time() - t0, 1), by_ctrl={})
    for c in ("S3", "S4", "S4F"):
        m = (ctrl[sl] == c)
        if m.any():
            cb, ce = cyc[sl][m], pg[sl][m]
            summ["by_ctrl"][c] = dict(n=int(m.sum()), mismatches=int((res[sl][m] != E[sl][m]).sum()),
                                      cycles_max=int(cb.max()), cycles_mean=round(float(cb.mean()), 1),
                                      cycles_p99=int(np.percentile(cb, 99)), emul_gcc_max=int(ce.max()),
                                      board_minus_emul_mean=round(float((cb - ce).mean()), 1),
                                      board_over_emul_ratio_mean=round(float((cb / np.maximum(ce, 1)).mean()), 3))
    json.dump(summ, open(os.path.join(out, "replay_summary.json"), "w"), indent=1)
    np.savez_compressed(os.path.join(out, "replay_arrays.npz"), result=res, cycles=cyc, start=start, end=n_end)
    return summ, cyc[sl], pg[sl], ctrl[sl]


def plot_cycles(out, cyc, pg, ctrl, board):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8))
    cols = {"S3": "#257de0", "S4": "#f47230", "S4F": "#00b894"}
    for c in ("S3", "S4", "S4F"):
        m = ctrl == c
        if m.any():
            ax[0].plot(pg[m], cyc[m], "o", ms=2.5, alpha=0.4, color=cols[c], mec="none", label={"S3": "S3", "S4": "S4p", "S4F": "S4"}[c])
            ax[1].hist(cyc[m], bins=60, histtype="stepfilled", alpha=0.6, color=cols[c], label={"S3": "S3", "S4": "S4p", "S4F": "S4"}[c])
    lim = max(cyc.max(), pg.max()) * 1.05
    ax[0].plot([0, lim], [0, lim], ":", color="#666")
    ax[0].set_xlabel("Emulator-predicted cycles (gcc -Os build)")
    ax[0].set_ylabel("Measured cycles on board")
    ax[0].legend(fontsize=8)
    ax[1].set_yscale("log")
    ax[1].set_xlabel("Measured cycles per decision")
    ax[1].set_ylabel("Decisions")
    fig.suptitle(board, fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "cycles.png"), dpi=300)
    plt.close(fig)


# ------------------------------------------------------------------ current
class PPK2Logger:
    """Nordic Power Profiler Kit II via the ppk2-api package (pip install ppk2-api)."""

    def __init__(self, mode, mv):
        from ppk2_api.ppk2_api import PPK2_API
        ports = PPK2_API.list_devices()
        if not ports:
            raise SystemExit("no PPK2 found")
        port = ports[0][0] if isinstance(ports[0], (list, tuple)) else ports[0]
        self.p = PPK2_API(port, timeout=1, write_timeout=1, exclusive=True)
        self.p.get_modifiers()
        if mode == "source":
            self.p.use_source_meter()
            self.p.set_source_voltage(mv)
            self.p.toggle_DUT_power("ON")
        else:
            self.p.use_ampere_meter()
        self.p.start_measuring()
        self._buf, self._run = [], False

    def _loop(self):
        while self._run:
            d = self.p.get_data()
            if d != b"":
                out = self.p.get_samples(d)
                samples = out[0] if isinstance(out, tuple) else out
                self._buf.extend(samples)
            time.sleep(0.001)

    def measure(self, fn):
        """Average current (mA) while fn() runs; the first and last 10% are discarded."""
        self._buf, self._run = [], True
        th = threading.Thread(target=self._loop, daemon=True)
        th.start()
        fn()
        self._run = False
        th.join()
        s = np.asarray(self._buf, dtype=float)            # microamperes
        k = len(s) // 10
        s = s[k:len(s) - k] if len(s) > 20 else s
        return float(s.mean() / 1000.0), int(len(s))

    def close(self):
        try:
            self.p.stop_measuring()
        except Exception:
            pass


def ask_ma(prompt):
    while True:
        v = input(f"    {prompt} [mA]: ").strip().replace(",", ".")
        try:
            return float(v)
        except ValueError:
            print("    please type a number, e.g. 1.23 or 0.0015")


def current(link, out, inf, meter, seconds, ppk2_mode, mv):
    z = np.load(VEC)
    V, ctrl, pg = z["vectors"], z["ctrl"], z["cycles_emul_gcc"]
    worst = int(np.argmax(np.where(ctrl == "S4F", pg, -1)))           # the most expensive S4 decision
    # time one call to size the loop
    probe = transact(link, "L", V[worst].astype("<i4").tobytes() + struct.pack("<I", 2000))
    us_per = struct.unpack("<I", probe[:4])[0] / 2000.0
    n_loop = max(1, int(seconds * 1e6 / max(us_per, 1e-3)))
    states = [("kernel_loop", "worst-case S4 decision in a loop, marker high",
               lambda: transact(link, "L", V[worst].astype("<i4").tobytes() + struct.pack("<I", n_loop))),
              ("active_idle", "CPU busy-waiting without the kernel, marker high",
               lambda: transact(link, "A", struct.pack("<I", int(seconds * 1000)))),
              ("sleep", f"low-power sleep ({inf['sleep_mode']}), marker low",
               lambda: transact(link, "S", struct.pack("<I", int(seconds * 1000))))]
    res = dict(meter=meter, seconds=seconds, worst_vector=worst, us_per_call=us_per, loop_calls=n_loop, states={})
    log = PPK2Logger(ppk2_mode, mv) if meter == "ppk2" else None
    try:
        for name, desc, fn in states:
            print(f"\n  state '{name}': {desc}, {seconds:.0f} s")
            if meter == "manual":
                input("    set the meter to a suitable range and press Enter to start ")
                t0 = time.time()
                th = threading.Thread(target=fn)
                th.start()
                while th.is_alive():
                    sys.stdout.write(f"\r    running... {seconds - (time.time() - t0):5.1f} s left, read the meter now   ")
                    sys.stdout.flush()
                    time.sleep(0.5)
                print()
                ma = ask_ma(f"average current during '{name}'")
                res["states"][name] = dict(mA=ma, source="manual reading")
            else:
                ma, n = log.measure(fn)
                print(f"    {ma:.4f} mA ({n:,} samples)")
                res["states"][name] = dict(mA=ma, samples=n, source=f"PPK2 {ppk2_mode} meter")
    finally:
        if log:
            log.close()
    # derived figures for the paper's load model (Table 2)
    v, eta = 3.3, 0.85
    hz = inf["core_hz"]
    i_act = res["states"]["kernel_loop"]["mA"]
    i_idle = res["states"]["active_idle"]["mA"]
    i_slp = res["states"]["sleep"]["mA"]
    t_k = us_per / 1e6
    res["derived"] = dict(
        core_hz=hz, kernel_time_us_worst=round(us_per, 2),
        kernel_energy_uJ_worst=round(v * i_act * 1e-3 * t_k * 1e6, 4),
        kernel_increment_over_idle_mA=round(i_act - i_idle, 4),
        mcu_sleep_mWh_day=round(v * i_slp * 24 / eta, 4),
        mcu_active_window_mWh_day_modeA=round(v * i_act * 0.05 * 96 / 3600 / eta, 4),
        table2_replacements={"MCU sleep with RTC (mA)": round(i_slp, 5), "MCU active (sample + kernel) (mA)": round(i_act, 4)},
        note="Front-end, soil probe, radio and valve rows of Table 2 need their own hardware and are not measured here.")
    json.dump(res, open(os.path.join(out, "current.json"), "w"), indent=1)
    return res


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["info", "replay", "current", "all"])
    ap.add_argument("--port", required=True, help="serial port (COM5, /dev/ttyACM0) or exec:<path to host simulator>")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--meter", choices=["manual", "ppk2"], default="manual")
    ap.add_argument("--ppk2-mode", choices=["ampere", "source"], default="ampere")
    ap.add_argument("--ppk2-mv", type=int, default=3300)
    ap.add_argument("--seconds", type=float, default=20.0, help="duration of each current state")
    ap.add_argument("--out", default=os.path.join(ROOT, "hil", "runs"))
    a = ap.parse_args()
    if not os.path.exists(VEC):
        raise SystemExit("vectors missing: run python hil/host/export_vectors.py first")
    link = Link(a.port, a.baud, timeout=0.5)
    try:
        inf = info(link)
        tag = "".join(ch if ch.isalnum() else "_" for ch in inf["board"].split("(")[0].strip())[:30]
        out = os.path.join(a.out, dt.datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + tag)
        os.makedirs(out, exist_ok=True)
        json.dump(inf, open(os.path.join(out, "info.json"), "w"), indent=1)
        print(f"board: {inf['board']}\ncompiler: {inf['compiler']}\ncore clock: {inf['core_hz'] / 1e6:.3f} MHz, "
              f"cycle-counter overhead {inf['cycle_overhead']} cycles (subtracted)\noutput: {out}")
        lines = [f"Board: {inf['board']}", f"Compiler: {inf['compiler']}", f"Core clock: {inf['core_hz'] / 1e6:.3f} MHz"]
        if a.command in ("replay", "all"):
            print("\nreplaying vectors")
            summ, cyc, pg, ctrl = replay(link, out, a.start, a.limit)
            plot_cycles(out, cyc, pg, ctrl, inf["board"])
            lines += [f"Vectors replayed: {summ['n']:,}  mismatches vs host build: {summ['mismatches']}  ({summ['seconds']} s)"]
            for c, s in summ["by_ctrl"].items():
                lines.append(f"  {c:4s} n={s['n']:,} mismatches={s['mismatches']} cycles max={s['cycles_max']} mean={s['cycles_mean']} "
                             f"p99={s['cycles_p99']} | emulator (gcc) max={s['emul_gcc_max']} | board-emulator mean diff {s['board_minus_emul_mean']}")
                lines.append(f"       worst-case time at {inf['core_hz'] / 1e6:.0f} MHz: {s['cycles_max'] / inf['core_hz'] * 1e6:.1f} us")
        if a.command in ("current", "all"):
            print("\ncurrent measurement")
            r = current(link, out, inf, a.meter, a.seconds, a.ppk2_mode, a.ppk2_mv)
            lines += [f"Current ({r['meter']}): kernel loop {r['states']['kernel_loop']['mA']:.4f} mA, active idle "
                      f"{r['states']['active_idle']['mA']:.4f} mA, sleep {r['states']['sleep']['mA']:.5f} mA",
                      f"Worst-case decision: {r['derived']['kernel_time_us_worst']} us, {r['derived']['kernel_energy_uJ_worst']} uJ at 3.3 V",
                      f"MCU sleep energy: {r['derived']['mcu_sleep_mWh_day']} mWh/day; MCU active window (mode A): "
                      f"{r['derived']['mcu_active_window_mWh_day_modeA']} mWh/day"]
        open(os.path.join(out, "summary.txt"), "w").write("\n".join(lines) + "\n")
        print("\n" + "\n".join(lines))
    finally:
        link.close()


if __name__ == "__main__":
    main()
