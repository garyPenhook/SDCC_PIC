# Plan: Extending SDCC to modern PIC16 (enhanced mid-range) and PIC18 (K40/K42/K83/Q-series) devices

Base: SDCC 4.6.5 source snapshot r17356 (`sdcc-src-20261206-17356.tar.bz2`, extracted to `sdcc/`).
Ports involved: `sdcc/src/pic14` (14-bit core, SDCC target `-mpic14`) and `sdcc/src/pic16` (PIC18, `-mpic16`).

Date: 2026-12-06

---

## 1. Goal and scope

Make SDCC generate correct, linkable, testable code for the PIC devices Microchip currently
sells and that SDCC does not handle today:

| Port | New device families |
|---|---|
| `pic14` (enhanced mid-range, arch `16Exxx`) | PIC16F131xx, 132xx, 152xx, 153xx, 171xx, 175xx, 180xx, 181xx, 183xx (rest of family), 184xx, 188xx (rest), 191xx |
| `pic16` (PIC18) | PIC18F K40, Q10 ("legacy-plus"); K42, K83 ("K-class"); Q20, Q24, Q35, Q40, Q41, Q43, Q71, Q83, Q84 ("Q-class") |

Out of scope: dsPIC/PIC24, baseline 12-bit cores, PIC18 J/K22/K50/K80 (already supported), any C-language
front-end work.

Non-goals for the first milestone: peripheral driver libraries (SDCC's old `libio` for PIC18 is
legacy-peripheral-specific) and performance parity with XC8.

---

## 2. Where the facts in this plan come from

Every device/architecture fact below was taken from one of these, not from memory:

* **Microchip DFP EDC files** (`*.PIC` XML) installed on this machine:
  `~/.mchp_packs/Microchip/PIC18F-Q_DFP/1.31.492/edc/`, `~/.mchp_packs/Microchip/PIC18F-K_DFP/*/edc/`,
  `~/.mchp_packs/Microchip/PIC16F1xxxx_DFP/1.32.471/edc/`. These describe memory sectors, SFR addresses,
  config words, interrupt counts, bank count and stack depth for every part.
* **Data sheets** in `docs/` (searchable with the `pic-docs` MCP server):
  * DS40002214G — PIC18F06/16Q41
  * DS40002147 — PIC18F27/47/57Q43
  * DS40001919G — PIC18(L)F26/27/45/46/47/55/56/57K42
  * DS40002043 — PIC18F27/47Q10
  * DS40002343F — PIC16F17126/46
  * plus the other PIC16F15xxx/18xxx/13xxx sheets linked there.

Data-sheet citations use the form *DS number §section (PDF page)*.

---

## 3. What the hardware looks like: memory-model classes

The new parts do not form one family as far as the compiler is concerned. What matters to code
generation is where the access bank sits, how many banks there are and how wide the address fields are.
That gives four PIC18 classes and one PIC16 class.

### 3.1 PIC18 classes (from the EDC files)

| Class | Example parts | Banks (BSR bits) | Access RAM | Access SFRs | All SFRs | GPR top | Vectors | HW stack | EEPROM (hex addr) | Config range |
|---|---|---|---|---|---|---|---|---|---|---|
| **L** legacy (supported today) | 18F4620, K22, J | 16 (4) | 0x000–0x05F | 0xF60–0xFFF | 0xF60–0xFFF | ≤0xF60 | 0x08 / 0x18 | 31 | 0xF00000 | 0x300000–0x30000D |
| **L+** | 18F2xK40, 18F2xQ10 | 16 (4) | 0x000–0x05F | 0xF60–0xFFF | **0xE1F/0xE88/0xEA0–0xFFF** | ≤0xE88 | 0x08 / 0x18 | 31 | **0x310000** | 0x300000–0x30000B |
| **K** | K42, K83 | **64 (6)** | 0x000–0x05F | **0x3F60–0x3FFF** | **0x3700/0x3800–0x3FFF** | ≤0x2000 | **IVT** (68/79 sources) | 31 | 0x310000 | 0x300000–0x300009 |
| **Q** | Q20/24/35/40/41/43/71/83/84 | **64 (6)** | **0x500–0x55F** | **0x460–0x4FF** | **0x000–0x4FF** | ≤0x3700 (Q83) | **IVT** (70–125 sources) | **127/128** | **0x380000** | 0x300000–0x300023 (Q83) |

Core SFR addresses (EDC `SFRDef edc:_addr`):

| SFR | Class L/L+ (Q10) | K (27K42) | Q (16Q41) |
|---|---|---|---|
| STATUS | 0xFD8 | 0x3FD8 | 0x4D8 |
| WREG | 0xFE8 | 0x3FE8 | 0x4E8 |
| BSR | 0xFE0 | 0x3FE0 | 0x4E0 |
| FSR0L / FSR1L / FSR2L | 0xFE9 / 0xFE1 / 0xFD9 | 0x3FE9 / 0x3FE1 / 0x3FD9 | 0x4E9 / 0x4E1 / 0x4D9 |
| PRODL, TOSL, TBLPTRL, TABLAT, PCL, PCLATH, PCLATU | 0xFF3, 0xFFD, 0xFF6, 0xFF5, 0xFF9, 0xFFA, 0xFFB | 0x3Fxx (same low byte) | 0x4xx (same low byte) |
| Interrupt control | `INTCON` 0xFF2 | `INTCON0` 0x3FD2 | `INTCON0` 0x4D6 |
| NVM | `EECON1` 0xFA6 (class L) / `NVMCON0/1` (Q10) | `NVMCON1` 0x39E5 | `NVMCON0` 0x040 |

Key observation: **the low byte (the access-bank offset) of the CPU core registers is the same in all
classes** (STATUS = xxD8, WREG = xxE8, FSRs, PROD, TOS, TBLPTR, PCLATx). Only the high bits move.
`INTCON` is the exception: it is renamed `INTCON0` and its offset changes.

Instruction-set facts (verified):

* `MOVFF` reaches only 0x000–0xFFF. *"MOVFF has curtailed the source and destination range to the lower
  4 Kbyte space … For everything else, use MOVFFL."* — DS40002214G §45.1 (PDF p.839).
* `MOVFFL fs, fd` is a 3-word / 3-cycle instruction covering 0x0000–0x3FFF; either operand may be W
  — DS40002214G §45.1 (p.840); also present on K42 — DS40001919G §41.1.1 (p.690).
* `MOVLB` loads a **6-bit** literal into BSR<5:0> — DS40002214G §45.1 (p.841).
* `LFSR fn, k` loads a **14-bit** literal — DS40002214G §45.1 opcode table (p.807).
* Q41 access bank = *"the first 96 bytes of memory in Bank 5 (0500h-055Fh) and the last 160 bytes of
  memory in Bank 4 (0460h-04FFh)"* — DS40002214G §9.5.2 (p.68).
* K42 access SFRs are 0x3F60–0x3FFF in bank 63 — DS40001919G Fig. 4-4 / 4-7 (p.45, p.63).
* Vectored interrupts: with `MVECEN = 0` the IVT is disabled, high priority vectors to IVTBASE (default
  0x000008) and low priority to IVTBASE + 8 words (0x000018), so it is compatible with legacy PIC18.
  With `MVECEN = 1` the vector address is `IVTBASE + 2*vector_number` and each 16-bit table entry
  holds `ISR address >> 2` — DS40002214G §11.3.2–11.3.3, Table 11-1 (p.114–115), §11.12 (p.125–126).
* `INTCON0` bit 7 is `GIE/GIEH`, bit 6 `GIEL`, bit 5 `IPEN` (Q41, address 0x4D6) — DS40002214G §11.13.1 (p.127).
* The VIC does two-level automatic context saving — DS40002214G §11.6 (p.120). (Which registers it
  saves is not yet verified; see Phase 8.)
* Q41 supports the extended instruction set (XINST) like legacy parts — DS40002214G §9.5.2 (p.68).

### 3.2 PIC16 enhanced mid-range (from the EDC files and DS40002343F)

* `MOVLB` loads a **6-bit** literal (64 banks) — DS40002343F §41.2 (p.601–602). The EDC files list GPR
  sectors up to 0x1FFF (bank 63) on 16F17146/18877/19197.
* Linear data memory at 0x2000 (`LinearDataSector` 0x2000–0x2FF0 on 16F17146, up to 0x33B0 on 16F19197).
* Config words at 0x8007–0x800B (5 words) on 16F17146/18877/19197; 0x8007–0x800A on 16F18326.
* EEPROM (where present) at 0xF000–0xF0FF; DIA at 0x8100 and DCI at 0x8200 on 16F17146.
* Hardware stack depth 16 (EDC `hwstackdepth`).

---

## 4. What SDCC does today (code survey)

### 4.1 Device coverage

* `device/include/pic14/pic14devices.txt`: enhanced-core parts stop at 16F1xxx plus
  **16F18313/23/24/25/44/45 and 16F18855/75 only**. Nothing from 152xx/153xx/171xx/180xx/181xx/184xx/191xx/13xxx.
* `device/include/pic16/pic16devices.txt`: K20/K22/K50/K80/K90, J-series and legacy 18F only.
  **No K40, K42, K83, Q10 or any Q-series part.**
* Device headers/libdev live in `device/non-free/include/pic14|pic16` and `device/non-free/lib/pic14|pic16`
  (333 and 394 header files), produced by the perl scripts in `support/scripts/`
  (`pic14-header-parser.pl`, `pic16-header-parser.pl`, `pic16fam-h-gen.pl`, `pic18fam-h-gen.pl`,
  `optimize_pic16devices.pl`).

### 4.2 Toolchain dependency

Both ports emit **gpasm** syntax and link with **gplink** (gputils):
`src/pic16/main.c:1254` (`gplink … -w -r`), `src/pic16/main.c:1265` (`gpasm … -c`). Output starts with
`list p=…` and `__config`/`CONFIG` directives (`main.c:1004–1029`, `glue.c:1478–1494`). gputils supplies
the per-device processor table, BANKSEL/PAGESEL resolution, config-bit names and `.lkr` linker scripts.
**gputils is not installed on this machine.** Regression tests run on **gpsim**
(`support/regression/ports/pic16/spec.mk`, default `-p18f4620`).

### 4.3 PIC18 (`src/pic16`) assumptions that break on K/Q-class parts

| Location | Assumption | Effect on new parts |
|---|---|---|
| `src/pic16/device.h:63–72` (`PIC16_device`) | Only `RAMsize`, `acsSplitOfs`, config/idloc info, `xinst` | No way to describe access-bank base, SFR range, BSR width, IVT, MOVFFL, NVM type |
| `src/pic16/device.c:737–850` | Parser knows `ramsize`, `split`, `configrange`, `configword`, `idlocrange`, `idword`, `XINST` | Needs new keywords |
| `src/pic16/ralloc.h:129–192` | Core SFRs hard-coded at 0xFxx (`IDX_STATUS 0xfd8`, `IDX_INTCON 0xff2`, `IDX_EECON1 0xfa6`, …) | Wrong addresses on K (0x3Fxx) and Q (0x4xx); `INTCON`/`EECON*` do not exist there |
| `src/pic16/ralloc.h:191–192` | Debug regs `GPSIMIO`/`GPSIMIO2` at 0xF7F/0xF7E | 0xF7F is `NVMCON0` on 18F27Q10 per its EDC file |
| `src/pic16/ralloc.c:924–926` | User `__at` vars are in access bank iff `< split` or `0xF00+split … 0xFFF` | Wrong for K (0x3F60–0x3FFF) and Q (0x460–0x55F) |
| `src/pic16/main.c:288–300` | Stack sanity checks against `0xF00 + split` | Wrong SFR boundary on L+/K/Q |
| `src/pic16/pcode.c:59`, `gen.c:3345–3356` | Indirect calls save/clear/restore **`INTCON` bit 7** around the TOS manipulation | Must use `INTCON0` (bit 7 is still GIE/GIEH on Q41, DS40002214G §11.13.1) |
| `src/pic16/gen.c:9070–9077`, `pcode.c:4134–4141` | `LFSR` literals truncated to 12 bits ("Accessing memory at 0x%x truncated") | Pointers above 0xFFF become wrong; LFSR is 14 bits on K/Q |
| ~41 `POC_MOVFF` sites (`gen.c`, `genarith.c:1912`, `genutils.c:468–495`) and library asm | `MOVFF` reaches every register | SFRs above 0xFFF (all of K-class) and GPR above 0xFFF (K/Q) need `MOVFFL` or a BSR-based sequence |
| `src/pic16/pcode.c` instruction table | No `MOVFFL`/`MOVSFL` entries | Needs new pCode instructions + flow/peephole awareness (3-word instruction) |
| `src/pic16/main.c:1033–1070` `_pic16_genIVT` | Only reset + high (0x08) + low (0x18) vectors | OK for `MVECEN=0` compatibility mode; no IVT for `MVECEN=1` |
| `src/pic16/gen.c:3464–3530` | `__interrupt` numbers 0/1/2 → 0x0/0x8/0x18 | Need IVT vector numbers |
| `src/pic16/gen.c:3567–3600` | ISR prologue pushes STATUS, BSR, WREG, PRODL/H, FSR0L/H, PCLATH/U in software | Correct but redundant with VIC hardware context save |
| `src/pic16/glue.c:1749,1821` | `ramsize` default 0x200; data placement uses `RAMsize` as a contiguous size | Q-class GPR starts at 0x500 (access RAM), not 0 |
| `device/lib/pic16/startup/crt0i.c:105–106` | `bsf 0xa6,7,a` / `bcf 0xa6,6,a` (EECON1.EEPGD/CFGS by raw access offset) | On 27K42, 0x3FA6 is **T3CON**; on 27Q10 0xFA6 is **CCPR2H**; on 47K40 it is **CCPR2L** (EDC). Startup corrupts a peripheral register. |
| `device/lib/pic16/eeprom*_*.c` | `EECON1`/`EEADR`/`EEDATA` | K40/Q10/K42/Q use `NVMCON*`/`NVMADR*`/`NVMDAT*` |
| `device/lib/pic16/gptrget*.c` etc. | 24-bit generic pointer, tag in bits 7:6 of the top byte (00 code, 01 EEPROM, 1x data) | Still fine: data addresses ≤0x3FFF fit in 16 bits. EEPROM tag path needs the NVM rewrite. |
| `device/lib/pic16/strmusart.c` etc. | `TXREG`, `RCSTA` names | K42/Q UARTs use `UxTXB` etc.; library streams need per-class variants |

### 4.4 PIC16 (`src/pic14`) assumptions

| Location | Assumption | Effect |
|---|---|---|
| `src/pic14/pcode.c:1803–1811` | Core registers allocated with alias mask `0xf80` (5 bank bits → 32 banks) | Modern parts have 64 banks; core regs must be shared across banks 32–63 too (mask `0x1f80`) |
| `src/pic14/device.c:116–135, 226–480` | `bankmsk`, `maxram`, `memmap`, `regmap` read from `pic14devices.txt` | Format can express 64 banks, but nobody has generated those entries |
| `src/pic14/device.h:35` | `MAX_NUM_CONFIGS 16` | Enough (5 words) |
| `src/pic14` codegen | Objects allocated within one 80-byte bank; no use of linear memory (no 0x2000 references in `src/pic14`) | Arrays > 80 bytes cannot be placed; linear addressing via FSR is the fix |
| `device/lib/pic14` | Old EEPROM/flash access | NVMCON-based NVM on new parts |

---

## 5. The key decision: assembler/linker backend (Phase 0)

SDCC only produces assembly. Whatever assembles and links it has to know the new parts: their processor
IDs, 64-bank BANKSEL, `MOVFFL` encoding, 14-bit LFSR, the access-bank mapping for each class, config-bit
names, and linker scripts.

| Option | What it takes | Pros | Cons |
|---|---|---|---|
| **A. Fork and extend gputils** (vendor it into this repo as `gputils/`) | Processor-table entries; `MOVFFL`/`MOVSFL` encodings; 6-bit MOVLB/BANKSEL; 14-bit LFSR range check; per-device access-bank mapping for the `a` bit; config tables; `.lkr` scripts. All of it generated from EDC (Phase 1). | SDCC output stays unchanged; COFF/relocatable flow and gplink already integrated; keeps a fully FOSS toolchain | gputils is a second codebase to maintain. First check what upstream already supports. |
| **B. Target XC8's `pic-as`** (`/opt/microchip/xc8/v4.00`) | New emitter in `glue.c`/`main.c` (psect syntax, `-Wl` options), rebuild of all asm library sources | Microchip keeps device support current | Proprietary dependency; large rewrite of output and libraries; diverges from upstream SDCC |
| **C. Both, behind an emitter abstraction** | A, then B | Flexibility | Twice the testing |

**Recommendation: Option A.** Phase 0 starts by measuring what upstream gputils (latest release and
SVN head) already supports for the parts in §1. Only those numbers decide how big Phase 1d is.
Keep B as a fallback if the gputils fork turns out to cost more than the SDCC work itself.

---

## 6. Phased work plan

Each phase ends in a green build and green regression run on the **existing** devices. Nothing may
regress for class-L PIC18 or classic 16F parts.

### Phase 0: Baseline, toolchain and test harness

1. `git init` the tree and import the pristine snapshot as the first commit (base for every diff).
2. Build SDCC for `pic14`/`pic16` only:
   `./configure` with every other port disabled (`--disable-mcs51-port`, `--disable-z80-port`, …); the
   `pic14`/`pic16` ports and `non-free` libraries are on by default (`--disable-pic14-port`, `--disable-pic16-port`,
   `--disable-non-free` are the opt-outs).
3. Acquire gputils source (latest release + SVN head), build it under `~/.local/opt/gputils-*`, and run
   the existing `support/regression` for `pic16` (gpsim, 18F4620) and `pic14`. Record the baseline pass/fail
   list in `tests/baseline/`.
4. **gputils gap survey:** for each family in §1, check `gpasm -l` and the gputils processor table, config
   tables and `.lkr` scripts. Record which parts are missing and which instructions are not encoded
   (`MOVFFL`, `MOVSFL`, 6-bit `MOVLB`, 14-bit `LFSR`).
5. **New-device test harness:** gpsim does not model the K/Q parts or the newer 16F parts. Add a
   regression "emulator" wrapper that drives the **MPLAB X simulator through `mdb`** (MPLAB X v6.35 is
   installed, DFPs in `~/.mchp_packs`). Write `support/regression/ports/pic16-q41/` and
   `ports/pic14-17146/` with `spec.mk` + `support.c`. Pass/fail is reported through a fixed RAM mailbox
   that `mdb` reads after a breakpoint on `_exit`. Fall back to stdout over a simulated UART only if a
   mailbox is not workable.
6. Hardware smoke targets (for later phases): PIC18F16Q41 Curiosity Nano and a PIC16F17146 board.

*Exit:* reproducible build script `tools/build.sh`, baseline results committed, the gputils gap list
written down in `docs/gputils-gaps.md`, and a "hello mailbox" C program running under `mdb`.

### Phase 1: Device data generator (EDC → SDCC and gputils)

Replace the hand-maintained device lists with one generator fed by the installed DFPs.

1. `support/scripts/edc2sdcc.py` (Python stdlib only, `xml.etree`), reading `edc/*.PIC`:
   * **1a. `pic16devices.txt` entries** with new keywords (see Phase 3): `ramsize`, `split`,
     `accessram <lo> <hi>`, `accesssfr <lo> <hi>`, `sfrrange <lo> <hi>`, `gprrange` (one line per sector),
     `bsrbits 4|6`, `movffl 0|1`, `lfsrbits 12|14`, `ivt <n_vectors>`, `intcon INTCON|INTCON0`,
     `nvm eecon|nvmcon-k40|nvmcon-k42|nvmcon-q`, `eeprom <hexaddr> <size>`, `stackdepth`, config words with
     implemented masks (`DCRDef impl`) and defaults (`default`), idloc range, `XINST`.
   * **1b. `pic14devices.txt` entries** for every `16Exxx` part: `program`, `data`, `eeprom`, `enhanced 1`,
     `maxram`, `bankmsk 0x1f80` (64-bank parts), `config 0x8007 …`, `regmap` (core regs mirrored in all
     banks), `memmap` (shared 0x70–0x7F), plus new `linear 0x2000 <end>`.
   * **1c. Headers + libdev sources** for both ports (`device/non-free/include/pic14|pic16/*.h`,
     `device/non-free/lib/*/libdev/*.c`): SFRs, bitfield unions, legacy aliases (`LegacyAlias`),
     `#pragma config` names and values (`DCRFieldDef`/`DCRMode`), interrupt vector numbers
     (`edc:Interrupt` → `IRQ_<name>` enums for PIC18 K/Q).
   * **1d. gputils inputs** (if Option A): processor-table rows, config-bit tables, `.lkr` scripts
     (code, IVT area, access RAM, banks, config/idloc/EEPROM sections).
2. Golden tests: regenerate a few **already-supported** devices (18F45K22, 16F1939, 16F18855) and diff them
   against the existing files. Explain every difference, or fix the generator.
3. Licensing: EDC/DFP content is Microchip's. Generated headers/libdev go under `device/non-free/`, as the
   existing ones do. The generator itself goes under `support/scripts/`.

*Exit:* `make -C device/non-free` builds libdev for at least 16F17146, 16F18877, 18F27Q10, 18F47K40,
18F27K42, 18F16Q41, 18F57Q43, 18F27Q83, and the golden diffs are clean.

### Phase 2: PIC16 enhanced mid-range (`pic14` port). This is the quickest result.

1. Replace the hard-coded `0xf80` alias mask in `src/pic14/pcode.c:1803–1811` (and the `allocInternalRegister`
   fallback at :1825) with `pic->bankMask`. Audit every other use of `0x80`/`0x180`/`0xf80` bank math in
   `ralloc.c`, `pcode.c` and `glue.c`, and every place that turns a bank number into a `MOVLB` operand,
   so that 6 bank bits are handled.
2. Import the generated device entries and headers for all `16Exxx` parts (Phase 1b/1c).
3. Linear memory: let the allocator place objects larger than one bank's GPR window (80 bytes) in a
   `linear` section, and make codegen reach them through FSR0/FSR1 using linear addresses (0x2000+).
   Start with the simplest rule: any aggregate > 80 bytes goes to linear memory and is always accessed
   indirectly.
4. Config words: support 5-word config (`#pragma config` with names from the generated tables).
5. NVM library: `device/lib/pic14/enhanced/`: EEPROM/PFM read/write through `NVMCON1/NVMADR/NVMDAT`,
   including the unlock sequence. Take the exact sequence from each family's data sheet, which differ
   between 16F18xxx and 16F17xxx; check with pic-docs.
6. Regression: run the `pic14` regression on 16F17146 and 16F18877 under `mdb`. Then run the hardware
   smoke tests: GPIO toggle, UART print, EEPROM round-trip, interrupt on timer.

*Exit:* regression suite passes on 16F17146 and 16F18877 at the classic-part pass rate. Hardware smoke
tests pass on 16F17146.

### Phase 3: PIC18 device model refactor (no behaviour change)

Make the memory model data-driven before adding new classes, so that class L output stays identical
byte for byte.

1. Extend `PIC16_device` (`src/pic16/device.h:63`) with: `accessRamLo/Hi`, `accessSfrLo/Hi`,
   `sfrLo/Hi`, a GPR sector list, `bsrBits`, `hasMOVFFL`, `lfsrBits`, `nIvt`, `intconName`, `nvmType`,
   `eepromBase/Size`, `stackDepth`. Note the struct-copy trick for `using` at `device.c:722` (fields between
   `RAMsize` and `next` are memcpy'd); keep new fields in that range.
2. Parse the new keywords in `device.c` (Phase 1a list). Defaults are the current legacy values, so old
   entries mean exactly what they mean today.
3. Replace `IDX_*` constants (`ralloc.h:129–192`) with a per-device core-SFR table filled at device init:
   address = `accessSfrBase | low_byte` for STATUS/WREG/BSR/FSRx/PROD/TOS/TBLPTR/PCLATx (same low byte
   in every class, §3.1); INTCON/INTCON0 and NVM registers looked up by name from the device data.
   Move `GPSIMIO` out of SFR space (or make it a debug-only, per-device option).
4. Add helpers in one place (`device.c`) and use them everywhere:
   * `pic16_isAccessAddr(addr)`: replaces `ralloc.c:924–926`.
   * `pic16_accessOffset(addr)`: for emitting `a=0` operands.
   * `pic16_isSfrAddr(addr)`, `pic16_bankOf(addr)`: replace the `0xF00 + split` checks in `main.c:288–300`.
5. Data placement in `glue.c`: emit sections for the device's real GPR sectors and access-RAM range
   instead of assuming GPR = `0 … RAMsize-1`.
6. Verify: class-L regression (gpsim) and a byte-for-byte `.asm` diff of the regression corpus before and
   after for 18F4620, 18F45K22, 18F26J50.

*Exit:* zero diffs in generated asm for class-L devices; regression unchanged.

### Phase 4: Class L+ (K40, Q10)

These are mostly data and library changes; codegen is unchanged apart from BANKSEL for the non-access SFRs.

1. Generated device entries/headers for K40 and Q10.
2. Non-access SFRs (below 0xF60): confirm the banksel logic (`pcode.c` BANKSEL insertion and the
   `opt_banksel` optimizer at `pcode.c:6951–7008, 8688+`) treats them as banked, which falls out of the
   Phase 3 helpers.
3. **Fix `crt0i.c:105–106`**: the raw `0xa6` EECON1 writes must be conditional on `nvmType == eecon`.
   On NVMCON parts, TBLRD reads program memory without that setup; confirm in DS40002043 (Q10) and the K40
   sheet before deleting it. Do the same for `crt0.c`/`crt0iz` variants. Build startup objects per NVM
   class (e.g. `crt0i_nvm.o`) and choose between them in `main.c` by device.
4. NVM library rewrite for `NVMCON0/1`, `NVMADRL/H/U`, `NVMDATL` (EEPROM at 0x310000), with unlock
   sequences from DS40002043 and the K40 data sheet.
5. Config words 0x300000–0x30000B from the generator.

*Exit:* 18F27Q10 and 18F47K40 pass the regression under `mdb`.

### Phase 5: Class K (K42/K83) and class Q codegen

1. **New instructions** in `src/pic16/pcode.c` / `pcode.h`: `MOVFFL` (3 words; mark as a 3-word skip
   target in flow analysis and in `pcodepeep.c`), `MOVSFL` only if XINST support is kept for these
   parts. Check that the `MOVLB` operand and the BANKSEL insertion/optimiser handle banks 16–63 when
   `bsrBits == 6`.
2. **Long moves:** introduce one helper `pic16_emitMove(src, dst)` that picks one of:
   * `MOVFF` if both addresses ≤ 0xFFF,
   * `MOVFFL` if the device has it,
   * `MOVF src,W` + `MOVWF dst` (with BANKSEL) as the fallback when W is free.
   Route all ~41 `POC_MOVFF` emission sites in `gen.c`, `genarith.c`, `genutils.c` through it. Watch the
   ISR prologue/epilogue and the `PCLATH/PCLATU` and `TOS` sequences, where W is live.
3. **LFSR 14-bit:** remove the 12-bit truncation (`gen.c:9070–9077`, `pcode.c:4134–4141` →
   `newpCodeOpLit14`); keep the 12-bit check only for `lfsrBits == 12`.
4. **Pointers:** confirm that `__data` pointers (16-bit) and generic pointers (24-bit, tag in top byte)
   carry 14-bit data addresses correctly through `gptrget*/gptrput*`, `memcpy*`, `memset`, and the
   stack/frame code (`FSR1`/`FSR2` as software stack/frame pointers).
5. **Access bank:** use `pic16_accessOffset()` everywhere an `a=0` operand is emitted. In particular,
   library `.c` files with inline asm that hard-code `, 0`/`, a` on SFRs need review. Core regs are fine
   because their low byte is unchanged; anything else must go through BANKSEL.
6. **Interrupt control:** `INTCON` → device's `intconName` in `gen.c:3345–3356` (GIE is still bit 7).
7. **Stack:** default stack placement in GPR (not access RAM); `--stack-loc` checks use the new helpers;
   reflect 127-deep return stack only in documentation (no codegen effect).
8. **Startup:** class-K/Q `crt0*` (no EECON1; stack init with 14-bit `LFSR`; clear/copy loops using
   14-bit pointers).
9. **XINST:** Q41 documents an extended instruction set (DS40002214G §9.5.2). Keep `--extended`
   unsupported on K/Q in the first pass (emit an error), and make the `XINST=OFF` default warning at
   `glue.c:1785` driven by the device data.

*Exit:* regression passes under `mdb` for 18F27K42, 18F16Q41, 18F57Q43, 18F27Q83 at the class-L pass rate.
Hardware smoke tests on the 18F16Q41 Curiosity Nano: GPIO, UART1, timer interrupt in compatibility mode
(`MVECEN=OFF`).

### Phase 6: Vectored interrupts (`MVECEN = 1`)

1. Syntax: keep `__interrupt 1`/`__interrupt 2` (high/low, compatibility mode). Add
   `__interrupt(IRQ_xxx)`, with vector numbers coming from the generated header enums (from
   `edc:Interrupt`), plus a `default` handler. Parser: `src/SDCC.y` interrupt attribute; port hook to
   validate the number against `nIvt`.
2. Emit the IVT as an absolute section at IVTBASE (default 0x000008, option `--ivt-base=`): one 16-bit
   word per vector containing `ISR >> 2` (DS40002214G §11.3.2). Unused vectors point at the default
   handler. ISRs must be placed on 4-byte-aligned addresses, so emit `align 4` or the gputils equivalent.
3. `_pic16_genIVT` (`main.c:1033`) and the absolute-symbol logic in `gen.c:3464–3530` must branch on
   `MVECEN` mode: select it with `#pragma config MVECEN=ON` detection (as `has_xinst_config` already does)
   or with a command-line flag.
4. Priority: `IPRx`-based priority stays user code; the compiler only needs to know which ISRs may run
   at low priority, so that it does not use `RETFIE FAST` in them.

*Exit:* a test with three vectored ISRs (timer, UART RX, default) passes under `mdb` and on hardware.

### Phase 7: Libraries

1. NVM (EEPROM/PFM) for every NVM class. Rebuild the `__eeprom` generic-pointer paths
   (`eeprom*_gptr*.c`) per class.
2. Streams (`strmusart.c`, `strmmssp.c`): K42/Q UART and SPI/I2C register names differ. Provide
   class-specific variants or a small HAL keyed on generated header macros.
3. `libio` (legacy peripheral library): mark it legacy-only and do not port it.
4. Make sure `--use-non-free` picks the right `libdev` and startup object for the selected device class.

### Phase 8: Optimisation (after correctness)

* ISR prologue/epilogue: skip software saves of registers the VIC already saves in hardware (first check
  the register list in DS40002214G §11.6 / Fig. 11-6 and the `SHADCON` register).
* BANKSEL optimiser for 64 banks and for the split access bank on Q-class.
* Prefer access-RAM placement of hot temporaries (now 0x500–0x55F on Q).
* PIC16: replace repeated BANKSELs with linear-FSR access for large structs.
* Size/speed comparison against XC8 (free mode) on a fixed benchmark set.

### Phase 9: Documentation and release

* `doc/sdccman.lyx` PIC sections: new devices, classes, interrupt syntax, NVM library, toolchain
  requirements (gputils fork version).
* `ChangeLog` entries per phase.
* Optional: offer the generator and model refactor upstream to SDCC (separate decision).

---

## 7. Testing strategy

| Layer | Tool | Devices |
|---|---|---|
| Compiler unit/regression (existing) | `support/regression` + gpsim | 18F4620, 16F877A/16F1939 (class L, classic): no-regression gate |
| Regression on new parts | `support/regression` + `mdb` wrapper (Phase 0.5) | 16F17146, 16F18877, 18F27Q10, 18F47K40, 18F27K42, 18F16Q41, 18F57Q43, 18F27Q83 |
| Assembler encoding | gpasm listing vs. data-sheet opcode tables | MOVFFL, MOVLB (6-bit), LFSR (14-bit), BANKSEL in banks 16–63 |
| Generated asm diff | Before/after `.asm` for class L | Phase 3 gate |
| Startup / NVM / interrupts | Targeted C tests under `mdb` | Each NVM class, both IVT modes |
| Hardware smoke | PIC18F16Q41 CNANO, PIC16F17146 board | GPIO, UART, timer ISR, EEPROM round-trip |

---

## 8. Risks and open questions

1. **gputils effort** is unknown until the Phase 0 survey. It could be larger than the SDCC work. That is
   what decides between Option A and Option B.
2. **No open simulator** for K/Q parts. `mdb` is proprietary but free, and the regression suite will
   depend on it for new parts.
3. **W liveness around long moves**: the `MOVF/MOVWF` fallback needs W to be free. Prefer `MOVFFL` on
   every K/Q part (all have it), and keep the fallback only for odd cases.
4. **Three-word instructions** (`MOVFFL`) after skip instructions: the skip only skips one word, and the
   data sheets encode the 2nd/3rd words as `NOP`-like (`1111 …`) so that skipping is safe
   (DS40002214G §7.4.3 example, p.31–32). Flow analysis and peephole size accounting must count 3 words.
5. **Errata**: check family errata (e.g. DS80000901 for Q41, DS80000832 for Q10, DS80001009 for 16F17146)
   with pic-docs `search_errata` before finalising NVM and interrupt code.
6. **Licensing** of EDC-derived output (keep it in `non-free/`, as the current headers are).
7. **Upstream drift**: this is a snapshot (r17356). Keep the changes in small, rebasable commits.

---

## 9. Suggested order and rough size

| Phase | Depends on | Relative size |
|---|---|---|
| 0 Baseline + harness + gputils survey | — | M |
| 1 EDC generator | 0 | L |
| 2 PIC16 enhanced mid-range | 1 | M |
| 3 PIC18 model refactor | 0 | M |
| 4 Class L+ (K40/Q10) | 1, 3 | S–M |
| 5 Class K/Q codegen | 1, 3 (and gputils from 0/1d) | L |
| 6 Vectored interrupts | 5 | M |
| 7 Libraries | 4, 5 | M |
| 8 Optimisation | 5–7 | open-ended |
| 9 Docs | all | S |

The first user-visible result is Phase 2 (modern PIC16, e.g. 16F17146). The first PIC18 result is
Phase 4 (Q10/K40), followed by Phase 5 (Q41/Q43/K42).
