"""Processor-in-the-loop (emulated): execute the linked Cortex-M0+ image of the kernel in Unicorn
(ARMv6-M Thumb) on recorded kernel input vectors and compare with the host build.

Cycle counts are estimated from the executed instruction stream with the Cortex-M0+ timing of the
ARM Technical Reference Manual (single-cycle multiplier; taken branches 2 cycles; BL 3; loads and
stores 2; PUSH/STM 1+N; POP/LDM 1+N, +2 when PC is loaded). Instruction counts are exact.
"""
from __future__ import annotations

import struct

import numpy as np
from capstone import CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, Cs
from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

FLASH, RAM = 0x00000000, 0x20000000
STOP = 0x00007F00          # return address (inside mapped flash, never executed)
NF = 14


class M0PlusPIL:
    def __init__(self, elf_path: str):
        with open(elf_path, "rb") as f:
            elf = ELFFile(f)
            self.entry = None
            for sym in elf.get_section_by_name(".symtab").iter_symbols():
                if sym.name == "bswis_decide":
                    self.entry = sym["st_value"] & ~1
            segs = [(s["p_paddr"], s.data()) for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.uc.mem_map(FLASH, 32 * 1024)
        self.uc.mem_map(RAM, 8 * 1024)
        self.code = bytearray(32 * 1024)
        for addr, data in segs:
            self.uc.mem_write(addr, data)
            self.code[addr:addr + len(data)] = data
        self.uc.mem_write(STOP, b"\x00\xbf\x00\xbf")       # NOPs
        self.md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
        self._cache = {}
        self.uc.hook_add(UC_HOOK_CODE, self._hook)
        self.trace = []

    def _hook(self, uc, address, size, _):
        self.trace.append((address, size))

    def _insn(self, addr):
        if addr not in self._cache:
            ins = next(self.md.disasm(bytes(self.code[addr:addr + 4]), addr, 1))
            self._cache[addr] = (ins.mnemonic, ins.op_str, ins.size)
        return self._cache[addr]

    def cycles(self, trace):
        cyc = 0
        for k, (addr, size) in enumerate(trace):
            mn, ops, sz = self._insn(addr)
            nxt = trace[k + 1][0] if k + 1 < len(trace) else STOP
            taken = nxt != addr + sz
            m = mn.split(".")[0]
            if m in ("bl",):
                cyc += 3
            elif m in ("bx", "blx"):
                cyc += 2
            elif m.startswith("b") and m not in ("bic", "bics"):
                cyc += 2 if taken else 1
            elif m in ("push", "stm", "stmia", "pop", "ldm", "ldmia"):
                n = ops.count(",") + 1 if "{" in ops else 1
                cyc += 1 + n + (2 if (m == "pop" and "pc" in ops) else 0)
            elif m.startswith("ldr") or m.startswith("str"):
                cyc += 2
            else:
                cyc += 1
        return cyc

    def decide(self, vec: np.ndarray):
        buf = struct.pack("<%di" % NF, *[int(v) for v in vec])
        self.uc.mem_write(RAM + 0x100, buf)
        self.uc.reg_write(UC_ARM_REG_SP, RAM + 8 * 1024 - 16)
        self.uc.reg_write(UC_ARM_REG_R0, RAM + 0x100)
        self.uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.trace = []
        self.uc.emu_start(self.entry | 1, STOP, count=100000)
        r0 = self.uc.reg_read(UC_ARM_REG_R0)
        r0 = r0 - (1 << 32) if r0 & 0x80000000 else r0
        tr = self.trace
        stack_low = None
        return r0, len(tr), tr
