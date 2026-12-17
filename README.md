# Hardware-in-the-loop harness

Replays the 50,490 kernel inputs recorded in the paper's software-in-the-loop run on a Cortex-M0+ board, checks every
result bit for bit, counts cycles per decision and logs current. Full instructions: `HIL_test_guide.docx` (built by
`python hil/make_guide.py <out.docx>`).

```
hil/
  vectors/hil_vectors.npz        50,490 inputs + expected outputs + emulator cycle predictions (also .bin, .csv)
  prebuilt/                      bswis_hil_rp2040.uf2 (Raspberry Pi Pico), bswis_hil_stm32l0.bin/.elf (Nucleo-L053R8), SHA256SUMS.txt
  target/hil_core.c, hil_port.h  protocol and measurement core; one small port per board
  target/port_rp2040/            pico-sdk 2.x CMake project (USB serial, marker GP2, code in RAM)
  target/port_stm32l0/           bare-metal Makefile (CMSIS headers only; USART2 to ST-LINK VCP, marker PA8, Stop-mode sleep)
  target/port_hostsim/           PC simulator of the target, for testing the host script without a board
  host/export_vectors.py         regenerate vectors/ from the model
  host/run_hil.py                info | replay | current | all
```

Quick start (Nucleo-L053R8, multimeter across JP6):

```bash
pip install numpy pyserial matplotlib
# copy hil/prebuilt/bswis_hil_stm32l0.bin to the NODE_L053R8 drive
python hil/host/run_hil.py --port COM5 all --meter manual          # or /dev/ttyACM0; --meter ppk2 for a PPK2
```

Results go to `hil/runs/<date_time>_<board>/` (replay.csv, replay_summary.json, current.json, cycles.png, summary.txt).

Status at release: protocol and full replay verified with the host simulator (50,490/50,490 identical); both board
firmwares compile without warnings (arm-none-eabi-gcc 13.2, pico-sdk 2.1.0, CMSIS device L0); not yet run on physical boards.
