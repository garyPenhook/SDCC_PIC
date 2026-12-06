# SDCC_PIC

Extending the [Small Device C Compiler (SDCC)](https://sdcc.sourceforge.net/) so that its PIC ports
support current Microchip 8-bit devices.

| SDCC port | Adds support for |
|---|---|
| `pic14` (`-mpic14`, enhanced mid-range) | PIC16F131xx, 132xx, 152xx, 153xx, 171xx, 175xx, 180xx, 181xx, 183xx, 184xx, 188xx, 191xx |
| `pic16` (`-mpic16`, PIC18) | PIC18F K40, Q10, K42, K83 and the Q-series (Q20, Q24, Q35, Q40, Q41, Q43, Q71, Q83, Q84) |

The starting point is the unmodified SDCC 4.6.5 source snapshot r17356 in [`sdcc/`](sdcc/).

## Status

**Phase 0 (baseline and test harness) done.** No compiler changes yet. The full plan is in
**[PLAN.md](PLAN.md)**. It covers:

* the memory-model classes of the new parts, taken from Microchip's device-pack (DFP) files and data
  sheets, with citations;
* every place in `src/pic14` and `src/pic16` that assumes the old memory layout, with file and line;
* a phased work plan (Phases 0–12), each phase with an exit test.

## Guiding decisions

1. **Stay close to the SDCC manual.** The PIC14/PIC16 chapters of the SDCC user guide
   ([`sdccman.pdf`](sdccman.pdf), source `sdcc/doc/sdccman.lyx`) are treated as a contract. The
   following keep working as documented:
   * command-line options, pragmas and predefined macros;
   * header and library names (`pic18fregs.h`, `libsdcc.lib`, `libc18f.lib`, …);
   * `__interrupt(n)`, the stack and memory models, and the generic-pointer format.

   New features, such as vectored interrupts on K42/Q parts, are added beside the documented ones and
   never change them. PLAN.md §5.1 lists the few manual paragraphs that will need rewording.
2. **Assembler/linker: XC8 `pic-as` first, then SDCC's own `sdas`/`sdld`.**
   * SDCC currently relies on gputils (`gpasm`/`gplink`), which does not cover these devices.
   * Microchip's `pic-as` (part of XC8) was tested here with the new parts. It handles `MOVFFL`, 6-bit
     `MOVLB` and 14-bit `LFSR`, and it accepts SDCC's `.asm`/`.o`/`.lib`/`.hex` file names. It is used
     first to get correct code quickly.
   * New `aspic14`/`aspic18` targets on SDCC's own assembler/linker then make the toolchain fully open
     source, with pic-as listings as the reference for checking instruction encodings.
3. **Device data is generated, not hand-written.** A generator reads Microchip's DFP `*.PIC` (EDC XML)
   files. It writes the device databases, headers and device libraries to the places the manual
   already documents.
4. **Testing.**
   * Existing regression suite: gputils/gpsim on the old parts, as the baseline.
   * New parts: the MPLAB X simulator driven through `mdb`.
   * Hardware: a PIC18F16Q41 Curiosity Nano and a PIC16F17146 board.

## Getting started

```sh
tools/setup-baseline-tools.sh   # gputils + gpsim, unpacked privately (no root); baseline only
tools/build.sh                  # SDCC with only pic14/pic16, out of tree in build/
tools/run-baseline.sh           # stock pic16/pic14 regression on gpsim -> tests/baseline/
tools/size-bench.py --compare tests/size/baseline.tsv   # flash/RAM against the reference, XC8 as yardstick
```

The simulator harness (RAM mailbox, picsim and MPLAB `mdb` runners, regression ports) is described in
[`tests/harness/README.md`](tests/harness/README.md).

## Repository layout

| Path | Contents |
|---|---|
| `sdcc/` | SDCC 4.6.5 source snapshot r17356. Compiler unmodified; regression ports `pic16-mbox`/`pic14-mbox` added |
| `tools/` | Build, baseline, pic-as and simulator-runner scripts |
| `tests/baseline/` | Stock regression results on gputils/gpsim: the reference for Phase 2 |
| `tests/harness/` | Mailbox protocol, hello-mailbox programs |
| `tests/size/` | Size benchmark programs and reference numbers (SDCC vs XC8) |
| `build/` | Out-of-tree build and test output. **Not committed** |
| `PLAN.md` | The extension plan |
| `sdccman.pdf`, `docs/doc/` | SDCC user documentation (user guide in PDF/HTML/text, sdas and ucsim docs) |
| `docs/*.pdf` | Microchip data sheets used as references. **Not committed** (Microchip copyright); download them from microchip.com |

## Requirements

* A C/C++ toolchain to build SDCC (see `sdcc/doc/INSTALL.txt`).
* MPLAB XC8 (for `pic-as`, until the sdas backend lands) and the Microchip device packs for the target
  parts.
* MPLAB X (`mdb`) and/or [picsim](https://github.com/garyPenhook/PIC_Simulator) (`~/apps/picsim`) to run the regression tests on the new devices.
* gputils + gpsim for the Phase 0 baseline only (`tools/setup-baseline-tools.sh`).

## Licence

SDCC is distributed under the GPL (see `sdcc/COPYING`, `sdcc/LICENSE` and the licence headers in each file); the repository-level `LICENSE` is GPL v3. Device
headers and libraries derived from Microchip data are kept under `sdcc/device/non-free/`, as in upstream
SDCC. See the SDCC manual for what that means for compiled programs.
