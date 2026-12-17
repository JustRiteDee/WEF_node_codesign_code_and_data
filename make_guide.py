"""Build the hardware-in-the-loop test guide (.docx).   python hil/make_guide.py <out.docx>"""
import json
import os
import sys

import numpy as np
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
z = np.load(os.path.join(ROOT, "hil", "vectors", "hil_vectors.npz"))
R = json.load(open(os.path.join(ROOT, "results", "results.json")))
ctrl, pg, pc = z["ctrl"], z["cycles_emul_gcc"], z["cycles_emul_clang"]
N = len(z["vectors"])

doc = Document()
st = doc.styles["Normal"]
st.font.name = "Calibri"
st.font.size = Pt(11)
for s in doc.sections:
    s.left_margin = s.right_margin = Cm(2.2)
    s.top_margin = s.bottom_margin = Cm(2.0)
for lvl in (1, 2):
    hs = doc.styles[f"Heading {lvl}"]
    hs.font.name = "Calibri"
    hs.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)


def P(text, bold_lead=None, size=None, italic=False):
    p = doc.add_paragraph()
    if bold_lead:
        r = p.add_run(bold_lead)
        r.bold = True
    r = p.add_run(text)
    r.italic = italic
    if size:
        r.font.size = Pt(size)
    return p


def B(text, lead=None, style="List Bullet"):
    p = doc.add_paragraph(style=style)
    if lead:
        p.add_run(lead).bold = True
    p.add_run(text)
    return p


def CODE(text):
    for line in text.strip("\n").split("\n"):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.left_indent = Cm(0.6)
        r = p.add_run(line)
        r.font.name = "Consolas"
        r.font.size = Pt(9.5)
        sh = OxmlElement("w:shd")
        sh.set(qn("w:val"), "clear")
        sh.set(qn("w:fill"), "F2F2F2")
        p._p.get_or_add_pPr().append(sh)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def T(header, rows, widths=None):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        c.text = ""
        r = c.paragraphs[0].add_run(h)
        r.bold = True
        r.font.size = Pt(9.5)
        sh = OxmlElement("w:shd")
        sh.set(qn("w:val"), "clear")
        sh.set(qn("w:fill"), "DCE6F2")
        c._tc.get_or_add_tcPr().append(sh)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            cells[i].paragraphs[0].add_run(str(v)).font.size = Pt(9.5)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    doc.add_paragraph()


# ------------------------------------------------------------------ title
t = doc.add_paragraph()
t.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = t.add_run("Hardware-in-the-loop test guide")
r.bold = True
r.font.size = Pt(18)
t = doc.add_paragraph()
t.alignment = WD_ALIGN_PARAGRAPH.CENTER
t.add_run("Replaying the 50,490 recorded irrigation decisions on a Cortex-M0+ board and logging cycles and current").italic = True
P("Accompanies the manuscript: Transducer calibration, not readout electronics, sets the water–food outcome of plant-bioelectronic "
  "solar irrigation: an error-budgeted co-design. Code: hil/ in WEF_node_codesign_code_and_data.zip.", size=9.5, italic=True)

# ------------------------------------------------------------------ 1
doc.add_heading("1. What this test does and why it matters", 1)
P("The manuscript verifies the integer decision kernel in software-in-the-loop and on an instruction-level emulation of a "
  "Cortex-M0+. Reviewers at an electronics journal will ask for execution on real silicon and for measured current. This "
  "harness provides both with one board and about an hour of work:")
B(f" all {N:,} kernel inputs recorded during the paper's software-in-the-loop run (seed 42, 10-bit front-end, controllers "
  "S3, S4p and S4, three sites, 22 years, both seasons) are sent to the board; every result is checked "
  "bit for bit against the host build.", "Correctness:")
B(" the board counts the CPU cycles of every decision with interrupts disabled and compares them with the emulator "
  "prediction for the same compiler.", "Timing:")
B(" the board holds three steady states (worst-case kernel in a loop, CPU active without the kernel, low-power sleep) "
  "while you read a multimeter or a power analyser; the script turns the readings into the MCU rows of Table 2.", "Current:")
P("What it does not measure: the OECT bias, transimpedance stage, soil probe, LoRa radio and valve rows of Table 2. Those "
  "need the full node hardware; the manuscript keeps them as representative assumptions.", italic=True)

# ------------------------------------------------------------------ 2
doc.add_heading("2. What you need", 1)
T(["Item", "Option A (lowest cost)", "Option B (for current figures)"],
  [["Board", "Raspberry Pi Pico or Pico H (RP2040)", "STM32 Nucleo-L053R8 (STM32L053R8)"],
   ["Cable", "USB micro-B data cable", "USB mini-B cable (on-board ST-LINK)"],
   ["Firmware", "hil/prebuilt/bswis_hil_rp2040.uf2", "hil/prebuilt/bswis_hil_stm32l0.bin"],
   ["Host link", "USB serial (appears as COMx or /dev/ttyACM0)", "ST-LINK virtual COM port, 115200 baud"],
   ["Good for", "Bit-exact replay, cycle counts", "Bit-exact replay, cycle counts, MCU active and sleep current"],
   ["Not good for", "Sleep current (board regulator dominates, mA range)", "–"]],
  [3.2, 6.3, 6.3])
P("Current meter, any one of:")
B(" a digital multimeter with a µA range (manual mode). Cheapest; good for active current, adequate for sleep current if "
  "the meter has a 400 µA or lower range.", "Multimeter")
B(" Nordic Power Profiler Kit II (automatic mode, pip install ppk2-api). Best: samples at 100 kS/s and handles µA to mA.",
  "PPK2")
P("Computer: Windows, macOS or Linux with Python 3.10+, and the packages numpy, pyserial and matplotlib "
  "(pip install numpy pyserial matplotlib).")

# ------------------------------------------------------------------ 3
doc.add_heading("3. Prepare the vectors (once)", 1)
P("The archive already contains hil/vectors/hil_vectors.npz. To regenerate it from the model (about 3 minutes), run from "
  "the archive's top folder:")
CODE("python bswis/prepare_data.py\npython hil/host/export_vectors.py")
P("It reports the number of vectors and confirms that the emulated Cortex-M0+ builds (clang and gcc) agree with the "
  "host build on every one. Expected output:")
CODE(f"vectors: ({N}, 14)\nemulated clang: mismatches 0, max cycles {int(pc.max())}\nemulated gcc: mismatches 0, max cycles {int(pg.max())}")

# ------------------------------------------------------------------ 4
doc.add_heading("4. Flash the board", 1)
doc.add_heading("Raspberry Pi Pico", 2)
B("Hold the BOOTSEL button and plug the Pico into the computer. A drive called RPI-RP2 appears.", style="List Number")
B("Copy hil/prebuilt/bswis_hil_rp2040.uf2 onto that drive. The Pico restarts and appears as a USB serial port.", style="List Number")
B("Find the port: Windows Device Manager → Ports (COM5, say); Linux /dev/ttyACM0; macOS /dev/cu.usbmodem…", style="List Number")
doc.add_heading("STM32 Nucleo-L053R8", 2)
B("Plug the Nucleo in. A drive called NODE_L053R8 appears.", style="List Number")
B("Copy hil/prebuilt/bswis_hil_stm32l0.bin onto that drive. The ST-LINK LED blinks and the board restarts.", style="List Number")
B("Find the ST-LINK virtual COM port as above.", style="List Number")
P("To rebuild instead of using the prebuilt files: Pico — set PICO_SDK_PATH to a pico-sdk 2.x checkout and build "
  "hil/target/port_rp2040 with CMake; Nucleo — run make in hil/target/port_stm32l0 with CMSIS_DEVICE and CMSIS_CORE "
  "pointing to the STMicroelectronics cmsis-device-l0 and cmsis-core repositories. Both use arm-none-eabi-gcc; the "
  "kernel is compiled at -Os.", italic=True)

# ------------------------------------------------------------------ 5
doc.add_heading("5. Wire the current measurement", 1)
T(["Board", "Where to measure", "Marker signal (optional)"],
  [["Nucleo-L053R8", "Remove jumper JP6 (IDD). Connect the meter's A/µA input to one pin of JP6 and COM to the other. "
    "This measures the MCU supply only.", "PA8 (Arduino D7) goes high during the kernel loop and active states."],
   ["Pico", "Power the Pico through VSYS from a bench supply with the meter in series, or use a PPK2 in source mode. "
    "Expect a few mA even in sleep: the board regulator and USB stay powered.", "GP2 (pin 4)."]],
  [3.0, 8.5, 4.3])
P("With a PPK2 in ampere-meter mode, connect VIN/VOUT across JP6 and the PPK2 D0 logic input to the marker pin. "
  "Keep the multimeter on a fixed range during each state: auto-ranging meters can glitch the supply when they switch.")

# ------------------------------------------------------------------ 6
doc.add_heading("6. Run the test", 1)
P("Check the connection first:")
CODE("python hil/host/run_hil.py --port COM5 info")
P("Then run the replay and the current measurement together:")
CODE("python hil/host/run_hil.py --port COM5 all --meter manual\n"
     "python hil/host/run_hil.py --port /dev/ttyACM0 all --meter ppk2 --ppk2-mode ampere")
T(["Step", "What happens", "Time"],
  [["Replay", f"{N:,} vectors are sent in batches of 32; each result and cycle count comes back and is checked.",
    "Pico: ~1 min; Nucleo at 115200 baud: ~6 min"],
   ["Kernel loop", "The most expensive S4 decision runs repeatedly with the marker high.", "20 s"],
   ["Active idle", "The CPU busy-waits without the kernel with the marker high.", "20 s"],
   ["Sleep", "The MCU enters its lowest-power mode (Nucleo: Stop with ultra-low-power regulator).", "20 s"]],
  [2.6, 9.6, 3.6])
P("In manual mode the script pauses before each state, counts down while it runs, and asks you to type the average "
  "reading in mA (for 2.1 µA type 0.0021). Use --seconds 60 for steadier readings. If the replay is interrupted, resume "
  "with --start <index>; --limit <n> runs a subset.")

# ------------------------------------------------------------------ 7
doc.add_heading("7. What you get", 1)
P("Each run creates a folder hil/runs/<date_time>_<board>/ containing:")
T(["File", "Contents"],
  [["info.json", "Board, compiler, core clock, counter overhead subtracted from every measurement"],
   ["replay.csv", "One row per decision: controller, board result, host result, match flag, float reference, measured cycles, "
    "emulator cycles (gcc and clang builds)"],
   ["replay_summary.json", "Mismatches and cycle statistics (max, mean, 99th percentile) per controller, and the mean "
    "difference from the emulator"],
   ["cycles.png", "Measured against predicted cycles, and the distribution of measured cycles"],
   ["current.json", "Current in each state, worst-case decision time and energy, MCU sleep and active energy per day, and "
    "replacement values for the MCU rows of Table 2"],
   ["summary.txt", "One-page summary of all of the above"]], [4.0, 11.8])
doc.add_heading("What to expect", 2)
by = {c: int(pg[ctrl == c].max()) for c in ("S3", "S4", "S4F")}
B(" 0 mismatches. Any mismatch is a real finding (compiler, ABI or helper-library difference) and should be reported, "
  "with the indices from replay.csv.", "Mismatches:")
B(f" on the Nucleo (libgcc helpers, 0 flash wait states at 16 MHz) measured cycles should be close to the emulator "
  f"prediction for the gcc build: at most {by['S3']}, {by['S4']} and {by['S4F']} cycles for S3, S4p and S4. "
  "On the Pico, the SDK replaces the 64-bit divide with its own routine, so S4 cycles will differ from the prediction; "
  "the bit-exact results are what matter there.", "Cycles:")
B(" for the STM32L053 at 16 MHz the datasheet suggests a few mA when running and around 1 µA or less in Stop mode; the "
  "manuscript's load model assumed 3.0 mA active and 2 µA sleep.", "Current:")

# ------------------------------------------------------------------ 8
doc.add_heading("8. Putting the results in the manuscript", 1)
P("Once you have a clean run on the Nucleo, these are the places to update (and to highlight for the editor):")
T(["Where", "Replace", "With"],
  [["Results, kernel section, paragraph starting 'To execute the firmware…'",
    "'run in an instruction-level emulator … should be confirmed on hardware'",
    "'executed on an STM32L053R8 (Cortex-M0+, 16 MHz) … identical in every case; a decision took at most <max cycles> cycles "
    "(<µs> µs) …'"],
   ["Table 1", "Rows 'Emulated Cortex-M0+ vs host build' and 'Cycles per decision'", "Add the measured rows next to the emulated ones"],
   ["Table 2", "MCU sleep 0.002 mA; MCU active 3.0 mA", "Values from current.json (table2_replacements), marked 'measured'"],
   ["Results, energy section; Fig. 6", "Daily totals for modes A–C", "Re-run experiments/run_all.py block M with the "
    "measured MCU rows (edit LOAD in run_all.py), then figures.py"],
   ["Discussion, limitations", "'…but not on physical hardware, so clock-dependent timing and current draw remain estimates'",
    "'…and on an STM32L053R8 board, with MCU current measured; front-end, radio and valve currents remain representative "
    "values'"],
   ["Methods, kernel section", "Emulation description", "Add one sentence on the board, clock, compiler, link speed and meter"]],
  [4.2, 5.6, 6.0])

# ------------------------------------------------------------------ 9
doc.add_heading("9. Troubleshooting", 1)
T(["Symptom", "Cause and fix"],
  [["'struct size mismatch'", "Firmware and host disagree on the input layout. Reflash the prebuilt file from the same archive."],
   ["Timeout waiting for reply", "Wrong port or baud rate; on the Pico, close any serial monitor that holds the port; "
    "on the Nucleo, check that the ST-LINK firmware is current."],
   ["'reply CRC error' now and then", "Noisy cable or hub. Use a short cable directly on the computer; the replay can be "
    "resumed with --start."],
   ["Sleep current of several mA on the Nucleo", "JP6 bypassed, a debugger session still attached, or the LED/marker "
    "loading a pin. Power-cycle the board after flashing and measure across JP6 only."],
   ["Pico sleep current in mA", "Expected: the Pico board is not a low-power platform. Use the Nucleo for sleep figures."]],
  [4.5, 11.3])

# ------------------------------------------------------------------ 10
doc.add_heading("10. Protocol (for porting to another board)", 1)
P("Frames are little-endian and protected by CRC-16/CCITT-FALSE. Host to target: A5 5A, command, 16-bit length, "
  "payload, CRC. Target to host: 5A A5, status, 16-bit length, payload, CRC. Commands: I (information), D (up to 32 "
  "input structures of 56 bytes; returns result and cycles for each), L (one input and a repeat count; returns elapsed "
  "µs), A (busy for n ms), S (sleep for n ms). A new board needs only the 14 functions in hil/target/hil_port.h. The "
  "host simulator (hil/target/port_hostsim) runs the same core on a PC, so the full replay can be tested without a board:")
CODE("make -C hil/target/port_hostsim\npython hil/host/run_hil.py --port exec:hil/target/port_hostsim/hil_hostsim replay")
P("This was done before release: all 50,490 vectors returned bit-identical results through the protocol. The Pico and "
  "Nucleo firmware were compiled without warnings but have not yet been run on physical boards; the first run on your "
  "bench is that test.", italic=True)
doc.save(sys.argv[1])
print("wrote", sys.argv[1])
