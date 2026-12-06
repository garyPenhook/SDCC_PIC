# Plan: Extending SDCC to modern PIC16 (enhanced mid-range) and PIC18 (K40/K42/K83/Q-series) devices

Base: SDCC 4.6.5 source snapshot r17356 (`sdcc-src-20261206-17356.tar.bz2`, extracted to `sdcc/`).
Ports involved: `sdcc/src/pic14` (14-bit core, SDCC target `-mpic14`) and `sdcc/src/pic16` (PIC18, `-mpic16`).

Date: 2026-12-06 (revised: backend = pic-as then sdas; manual-compatibility rule added)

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
  saves is not yet verified; see Phase 11.)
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

What *is* installed is MPLAB XC8 v4.00 with its assembler **pic-as**
(`/opt/microchip/xc8/v4.00/pic-as/bin/pic-as`) and archiver **libr** (`/opt/microchip/xc8/v4.00/pic/bin/libr`).
Probe results (2026-12-06, scratch tests, not yet in the repo):

| Test | Result |
|---|---|
| PIC18F16Q41: `MOVFFL 0x1200,PORTA`, `MOVLB 40`, `LFSR 0,0x1234` | Assembles; `MOVFFL` words `0x0064 0xF800 …` |
| PIC16F17146: `MOVLB 63`, `BANKSEL PORTA`, `BANKMASK()` | Assembles |
| Separate assembly (`-c` → `.o`), archive with `libr r lib.lib x.o`, link `main.o lib.lib` | Works; hex is identical whether the archive is named `.a` or `.lib` |
| Source named `.asm` (SDCC's output name) | Needs `-xassembler-with-cpp` when the file uses `#include`/cpp; works with it |
| PIC18 data classes `COMRAM` (access RAM) and `BIGRAM` (banked), operands `,a` `,c` `,b`, `CONFIG name=value`, `ALIGN 4` | All accepted |
| Device support | Comes from the DFP: `-mdfp=<pack>/xc8` is required (error 2103 without it) |

Reference: `/opt/microchip/xc8/v4.00/docs/MPASM_to_MPLAB_XC8_PIC_Assembler_Migration_Guide.pdf`. SDCC's
gpasm output is MPASM-style, so this guide is the conversion table for the new emitter. Also
`MPLAB_XC8_PIC_Assembler_User_Guide.pdf` in the same folder.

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

## 5. Ground rule: stay as close to the SDCC manual as possible

The user-visible interface documented in `sdcc/doc/sdccman.lyx` (chapters *The PIC14*, line 53449, and
*The PIC16*, line 55443) is a **contract**. New behaviour is added beside it, never in place of it. The
aim is that the manual needs additions (new devices, new subsections) and only a few rewritten
paragraphs, all of them about the assembler/linker.

Design rules that follow from this:

1. **`sdcc` hides the assembler and linker.** Users keep running `sdcc -mpic16 -p18f16q41 foo.c` /
   `sdcc -mpic14 -p16f17146 …`. The driver supplies `-mcpu`, `-mdfp`, `-xassembler-with-cpp`, link
   placement and libraries itself. No new mandatory options.
2. **Keep every documented option, with the same meaning.** These include `-p<device>`, `-plist`/`-phelp`,
   `--use-non-free`, `--pstack-model=`, `--pno-banksel`, `--extended`, `--obanksel=`, `--denable-peeps`,
   `--no-optimize-goto`, `--optimize-cmp`, `--optimize-df`, `--asm=`, `--link=`, `--mplab-comp`,
   `--preplace-udata-with=udata_acs|udata_shr|udata_ovr`, `--ivt-loc=`, `--nodefaultlibs`, `--use-crt=`,
   `--no-crt`, `--debug-xtra`, `--debug-ralloc`, `--pcode-verbose`, `--calltree`, `--gstack`, and for PIC14
   `--stack-loc`, `--stack-size`, `--no-pcode-opt`, `--no-extended-instructions`. Options that only made
   sense for gpasm (`--mplab-comp`) stay accepted as no-ops.
3. **Keep every documented pragma** (`stack`, `code`, `library` with `ignore/c/math/io/debug`, `udata`,
   `config`) and the deprecated `__code __at(__CONFIGx)` config method. Config names for new parts come
   from the generated tables, so `#pragma config` works the same way for them.
4. **Keep file names and kinds:** `.asm` assembler output, `.o` objects, `.lib` libraries, `.hex` output;
   library names `libsdcc.lib`/`libsdcce.lib`, `libm.lib`/`libme.lib` (PIC14), `libc18f.lib`, `libm18f.lib`,
   `libio18f*.lib`, `libdebug.lib`, `pic18fxxxx.lib` (libdev); the `non-free` include/lib directories.
   (pic-as accepts all of these. See §4.2.)
5. **Keep header conventions:** `#include <pic18fregs.h>` selects the device header via its `#elif` chain;
   PIC14 device headers `pic16fxxxx.h`. Keep `<sfr>bits.<bit>`, `NO_BIT_DEFINES` and `NO_LEGACY_NAMES`.
6. **Keep the predefined macros:** `__SDCC_pic16`, `pic18fxxxx`, `__18Fxxxx`, `STACK_MODEL_nnn`,
   `__SDCC_MODEL_nnn` (and the PIC14 equivalents). New parts get the same pattern
   (`pic18f16q41`, `__18F16Q41`).
7. **Keep documented semantics:**
   * `__interrupt(n)` with n = 0 reset / 1 high (0x08) / 2 low (0x18), and `n` omitted = an ISR not
     tied to a vector. On K/Q parts this is exactly compatibility mode (`MVECEN=OFF`), DS40002214G
     §11.3.3.
   * ISR register saving list (WREG, STATUS, BSR, PROD, FSR0).
   * Small/large stack models with FSR1 = stack pointer and FSR2 = frame pointer.
   * Small/large memory models and pointer sizes.
   * The 3-byte generic pointer with the type in bits 7:6 of the top byte.
8. **New features are additive and opt-in.** For example, vectored interrupts (Phase 7) use a new pragma
   together with the already documented "n omitted" ISR form. No existing syntax changes meaning.

### 5.1 Manual impact (target)

| Manual section (line in `sdccman.lyx`) | Impact |
|---|---|
| PIC14 intro, device list (53449) | **Addition**: list new enhanced-core parts |
| PIC Code Pages (54060) | None |
| PIC14 Adding New Devices (54134) | **Rewrite** of the steps: generator instead of `inc2h.pl` on gputils `.inc`. Output files and their locations stay the same |
| PIC14 Interrupt Code (54203) | None |
| PIC14 Configuration Bits (54266) | None |
| PIC14 Linking and Assembling (54342) | **Rewrite**: pic-as/libr (later sdas/sdld) instead of gpasm/gplink/mpasm; sample Makefiles use `sdcc` as the link driver |
| PIC14 Command-Line Options, Environment Variables, Library (54686–55416) | None. Add one line on 64-bank/linear-memory parts under *Enhanced cores* |
| PIC14 Known Bugs (55416) | Update as fixed |
| PIC16 intro, device list (55443) | **Addition** |
| PIC16 Global/Port options (55871–56544) | None (`--mplab-comp` noted as a no-op) |
| Environment variables, preprocessor macros, directories (56544–57644) | None |
| Pragmas (57644) | `udata` paragraph: drop the `.lkr` SECTION example (the compiler places bank sections itself); `stack` paragraph: one sentence on the linker. Others unchanged |
| Header Files and Libraries, Libraries (58200–58416) | One sentence: "created with gplib" → "created with libr" (later sdar) |
| Building the libraries (58416) | One sentence: "if gputils are found" → "if pic-as is found"; commands unchanged |
| PIC16 Adding New Devices (58581) | **Rewrite** of the steps (generator). Same output files and locations |
| Memory Models, Stack, Functions, Return values (58775–59423) | None |
| Interrupts (59423) | None to existing text. **Addition**: subsection "Vectored interrupts (K42/K83/Q-series)" |
| Generic Pointers (59751) | One cell: "12-bit data pointer" → "12-bit (14-bit on K42/K83/Q) data pointer" |
| Configuration Bits (60042) | None |
| PIC16 C Libraries, Tips (60135–61441) | Additions for NVM/UART on new parts |
| Known Bugs: Extended Instruction Set, Regression Tests (61441–61849) | Update; regression via MPLAB simulator for new parts |

Phase 12 is checked against this table. Any change that would rewrite a row marked "None" needs an
explicit decision.

---

## 6. Assembler/linker backend: pic-as first, then sdas (decided 2026-12-06)

SDCC only produces assembly. The assembler/linker must know the new parts: processor IDs, 64-bank
BANKSEL, `MOVFFL`, 14-bit `LFSR`, per-class access-bank mapping, config-bit names, memory layout.

**Stage 1: XC8 `pic-as` (Phases 2–9).** Verified on this machine (§4.2): it handles every target class
today, gets device data from the installed DFPs, supports separate assembly, `.lib` archives and the
`.asm`/`.o`/`.lib`/`.hex` names the manual documents. Cost: a second assembler emitter in the ports and
conversion of the hand-written library assembly. Trade-off: a proprietary (free) dependency. Users must
install XC8, and SDCC cannot ship it.

**Stage 2: SDCC's own `sdas`/`sdld` (Phase 10).** New `aspic14`/`aspic18` targets in `sdcc/sdas/`
(asxxxx), following the existing small-MCU targets such as `aspdk14`. They make the toolchain fully
FOSS and in-tree. pic-as remains available through `--asm=`/`--link=` and serves as the **encoding
oracle** for testing.

**gputils** is not pursued. It stays usable only for the pre-existing devices, as a baseline during the
transition.

### 6.1 Emitter abstraction

All assembly text is produced in a few places: `glue.c` (sections, data, config, IVT),
`main.c` (`_pic16_genAssemblerStart`, `_pic16_genIVT`, tool command lines at `main.c:1254/1265`), pCode
printing in `pcode.c`, and the pic14 equivalents. Put these behind one table of emitter callbacks:

| Construct | gpasm (today) | pic-as | sdas (Stage 2) |
|---|---|---|---|
| Header | `list p=18f…`, `radix dec` | `PROCESSOR 18F…` | `.module`, target pseudo-op |
| Code section | `code` / `code <addr>` | `PSECT …,class=CODE,reloc=2` / absolute psect | `.area CODE` / `.org` |
| Access RAM data | `udata_acs` | `PSECT …,class=COMRAM,space=1,noexec` | `.area ACSRAM` |
| Banked data | `udata` | `PSECT …,class=BIGRAM` (or `BANKn`) | `.area DATA` |
| Shared/overlay data | `udata_shr`, `udata_ovr` | psect with `ovrld` | overlay area |
| Reserve | `res n` | `DS n` | `.ds n` |
| Config | `CONFIG k=v` / `__config` | `CONFIG k=v` | config area + `.db` |
| Bank select | `BANKSEL x` | `BANKSEL x` + `BANKMASK(x)` on operands | linker relocation |
| Access operand | `, 0` / `, 1` | `, a`/`, c` / `, b` | `, a` / `, b` |
| Globals/externs | `global` / `extern` | `GLOBAL` | `.globl` |

The pic-as spellings for `udata_shr` and `udata_ovr` (overlay/shared) and for absolute data must be
confirmed in the pic-as user guide in Phase 2. They are marked as unverified here.

`--preplace-udata-with=udata_acs|udata_shr|udata_ovr` keeps its documented keywords; the emitter maps
them to the backend's construct.

---

## 7. Phased work plan

Each phase ends in a green build and green regression run on the **existing** devices. Nothing may
regress for class-L PIC18 or classic 16F parts.

Each phase also runs the size benchmark (`tools/size-bench.py --compare tests/size/baseline.tsv`,
see `tests/size/README.md`). A phase may not make an SDCC row larger without a reason recorded in
its commit message; when the numbers change for good, the reference is rewritten in the same
commit (`--write`). New devices get benchmark rows when they become buildable (Phases 3, 5, 6).

### Phase 0: Baseline and test harness

1. Import the pristine snapshot as the first commit. **Done** (commit `1169042`).
2. Build SDCC for `pic14`/`pic16` only: `./configure` with every other port disabled
   (`--disable-mcs51-port`, `--disable-z80-port`, …). The `pic14`/`pic16` ports and `non-free` libraries
   are on by default (`--disable-pic14-port`, `--disable-pic16-port`, `--disable-non-free` are the
   opt-outs).
3. Baseline with today's toolchain: install distro `gputils` + `gpsim` and run `support/regression` for
   `pic16` (18F4620) and `pic14`. Record pass/fail in `tests/baseline/`. This is the reference the pic-as
   backend must match on old parts.
4. **MPLAB simulator harness:** gpsim does not model the K/Q parts or the newer 16F parts. Add a
   regression "emulator" wrapper that drives the **MPLAB X simulator through `mdb`** (MPLAB X v6.35
   installed, DFPs in `~/.mchp_packs`). Write `support/regression/ports/pic16-q41/` and
   `ports/pic14-17146/` with `spec.mk` + `support.c`. Pass/fail is reported through a fixed RAM mailbox
   that `mdb` reads after a breakpoint on `_exit`.
5. Hardware smoke targets for later phases: PIC18F16Q41 Curiosity Nano and a PIC16F17146 board.

*Exit:* reproducible `tools/build.sh`, baseline results committed, a "hello mailbox" program built with
pic-as (by hand) running under `mdb`.

**Status (2026-12-06): done.** What was built, and where it differs from the steps above:

* Step 2: `tools/build.sh` configures out of tree into `build/` (the `sdcc/` tree is never written
  to) with every port but pic14/pic16 disabled, plus `--disable-ucsim --disable-sdcdb`.
* Step 3: gputils 1.5.2 and gpsim 0.32.1 are the distro packages, unpacked without root into
  `~/.local/opt/sdcc-pic-baseline` by `tools/setup-baseline-tools.sh`; `tools/env.sh` puts them on
  `PATH`. `tools/run-baseline.sh` runs the stock `pic16` (18F4620) and `pic14` (16F877) suites and
  writes `tests/baseline/<port>/` (summary, per-case results, tool versions).
* Step 4: the harness supports **two simulators**: the MPLAB X simulator through `mdb`, and
  **picsim** (`~/apps/picsim`, the project owner's own simulator; ~0.1 s per run against ~30–60 s
  of `mdb` start-up; models 18F16Q41 family, 18F27Q10, K22, 16F171xx/152xx/131xx/132xx/180x6/183xx).
  picsim is the everyday runner, and `mdb` is the reference and covers the parts picsim lacks. One
  runner, `tools/run-sim.py`, drives both over the RAM-mailbox protocol in
  `tests/harness/README.md`.
* Step 4, ports: SDCC cannot target 18F16Q41/16F17146 until Phases 2/3/6, so ports for them could not
  run yet. Instead `ports/pic16-mbox` and `ports/pic14-mbox` (part chosen by `SDCC_PIC_PART`,
  simulator by `SDCC_PIC_SIM`) are proven now on **18F46K22** and **16F18345**, which today's
  SDCC + gputils builds and both simulators model. The 18F46K22 has the flash and RAM of the
  baseline's 18F4620; on the smaller 18F45K22 several tests no longer fit. The ports keep all
  their data at fixed addresses, so the tests' own data is laid out as in the stock ports (some
  tests write fixed addresses without reserving them). The new-device ports are thin variants
  added with the phases that make them buildable. Full runs of both ports, compared with the
  gpsim baseline (`tools/regression-results.py compare`), are still to be recorded.
* Found on the way, fixed in `device/lib/pic16/setjmp.c`: `longjmp` wrote TOSU/TOSH/TOSL with
  `MOVFF`, which the instruction set forbids ("The MOVFF instruction cannot use the PCL, TOSU,
  TOSH or TOSL as the destination register", DS40001412H p.385), and read its return value with
  an Access-Bank `MOVF` although the variable is relocatable (p.384). gpsim tolerated both;
  picsim and `mdb` each failed `setjmp.c` differently. Both now go through `MOVFF`/WREG, and
  `setjmp.c` passes under both simulators.
* Open, for Phase 2: `bug-3563.c` writes outside its objects on pic16 (in the mailbox ports it
  overwrites the mailbox; under gpsim the stray writes land where nothing reads them, so the
  baseline counts it as a pass).
* Exit check: `tests/harness/hello/hello_q41.S` and `hello_17146.S` (pic-as, by hand) print
  `hello mailbox` under both `mdb` and picsim.

### Phase 1: Device data generator (EDC → SDCC)

Replace the hand-maintained device lists with one generator fed by the installed DFPs. **Outputs go to
the same files and directories the manual documents**, so only the "how to add a device" steps change.

1. `support/scripts/edc2sdcc.py` (Python stdlib only, `xml.etree`), reading `edc/*.PIC`:
   * **1a. `pic16devices.txt` entries.** The existing keywords keep their meaning. New keywords default
     to today's behaviour: `accessram <lo> <hi>`, `accesssfr <lo> <hi>`, `sfrrange <lo> <hi>`, `gprrange`
     (one per sector), `bsrbits 4|6`, `movffl 0|1`, `lfsrbits 12|14`, `ivt <n_vectors>`,
     `intcon INTCON|INTCON0`, `nvm eecon|nvmcon-k40|nvmcon-k42|nvmcon-q`, `eeprom <hexaddr> <size>`,
     `stackdepth`; config words with implemented masks (`DCRDef impl`) and defaults; idloc range; `XINST`.
   * **1b. `pic14devices.txt` entries** for every `16Exxx` part (`program`, `data`, `eeprom`,
     `enhanced 1`, `maxram`, `bankmsk 0x1f80`, `config 0x8007 …`, `regmap`, `memmap`, plus new
     `linear 0x2000 <end>`).
   * **1c. Headers + libdev** in the documented places: `device/non-free/include/pic16/pic18f*.h` (and the
     `pic18fregs.h` `#elif` chain), `device/non-free/include/pic14/pic16f*.h`,
     `device/non-free/lib/*/libdev/*.c`. Same naming conventions (`<sfr>bits.<bit>`, `NO_BIT_DEFINES`,
     `NO_LEGACY_NAMES`, legacy aliases from `LegacyAlias`), config symbols for both `#pragma config` and
     the `__code __at(__CONFIGx)` method, and interrupt vector numbers (`edc:Interrupt` →
     `IRQ_<name>` macros, K/Q only).
   * **1d. Backend memory map:** per device, the code/IVT/access/bank/config/idloc/EEPROM regions the
     driver needs to place sections (pic-as `-Wl,-p`/class ranges now, sdld areas in Phase 10).
2. Golden tests: regenerate a few **already-supported** devices (18F45K22, 16F1939, 16F18855) and diff them
   against the existing files. Explain every difference, or fix the generator.
3. Licensing: EDC/DFP content is Microchip's. Generated headers/libdev go under `device/non-free/`, as the
   current ones do (the manual's non-free explanation stays valid).

*Exit:* generated headers/libdev compile for 16F17146, 16F18877, 18F27Q10, 18F47K40, 18F27K42, 18F16Q41,
18F57Q43, 18F27Q83, and the golden diffs are clean.

### Phase 2: pic-as backend (both ports, old devices first)

1. Introduce the emitter abstraction (§6.1). Keep the gpasm emitter as-is. Add a pic-as emitter.
   Selection: pic-as by default when found; gpasm when `--asm=gpasm` is given or pic-as is missing.
   Keep `--asm=`/`--link=` working as documented (full path of an external tool).
2. Driver (`main.c:1254/1265` and the pic14 equivalents): assemble with
   `pic-as -mcpu=<dev> -mdfp=<pack>/xc8 -xassembler-with-cpp -c x.asm -o x.o`; link with `pic-as` plus
   placement options derived from Phase 1d; produce `<name>.hex`. Locate pic-as and the DFP with the same
   kind of search cpic uses (`~/apps/PIC_C_Compiler/crates/backend/src/toolchain.rs`: explicit path, env
   var, `PATH`, install roots, newest version first). Add `SDCC_PIC_AS` / `SDCC_PIC_DFP` environment
   variables as overrides. These are additions to the manual's environment-variable list.
3. Symbols: SDCC refers to SFRs as `_PORTA` and defines them in libdev. Keep that model, so no dependency
   on Microchip's `xc.inc` names. Emit `PROCESSOR` only.
4. `#pragma udata bankN sym`, `#pragma code func addr`, `#pragma stack`, `--ivt-loc`: implement through
   psect placement chosen by the driver, so users need no linker script.
5. Convert the hand-written assembler in `device/lib/pic16` (`*.s`, `startup/*.c` inline asm,
   `gptr*.c`, `eeprom*.c`, `stack.s`, …) and `device/lib/pic14`. Prefer a common syntax subset that
   both assemblers accept. Use a small conversion script for the rest (guided by the MPASM→pic-as
   migration guide).
6. Library build: `device/lib/pic16/configure.gnu` + `make model-pic16` keep working (manual §Building the
   libraries). Detection switches from gputils to pic-as. Archives are made with `libr` and keep the
   `.lib` names.
7. Gate: on **old** devices (18F4620, 18F45K22, 16F877A, 16F1939) the regression built with pic-as and run
   under `mdb` matches the gpasm/gpsim baseline from Phase 0.

*Exit:* old-device parity with pic-as; `sdcc -mpic16 -p18f4620 foo.c` produces `foo.hex` with no user-visible
change apart from the tool that runs.

### Phase 3: PIC16 enhanced mid-range (`pic14` port). This is the quickest new-device result.

1. Replace the hard-coded `0xf80` alias mask in `src/pic14/pcode.c:1803–1811` (and the `allocInternalRegister`
   fallback at :1825) with `pic->bankMask`. Audit every other use of `0x80`/`0x180`/`0xf80` bank math in
   `ralloc.c`, `pcode.c` and `glue.c`, and every place that turns a bank number into a `MOVLB` operand,
   so that 6 bank bits are handled.
2. Import the generated device entries and headers for all `16Exxx` parts (Phase 1b/1c).
3. Linear memory: let the allocator place objects larger than one bank's GPR window (80 bytes) in a
   linear section, and make codegen reach them through FSR0/FSR1 using linear addresses (0x2000+).
   Start with the simplest rule: any aggregate > 80 bytes goes to linear memory and is always accessed
   indirectly.
4. Config words: the documented PIC14 method (`__code __at(_CONFIGn)`) for the 5-word config; config
   symbols come from the generated headers.
5. NVM library under `device/lib/pic14/enhanced/` (built into `libsdcce.lib`): EEPROM/PFM access through
   `NVMCON1/NVMADR/NVMDAT`, including the unlock sequence. Take the exact sequence from each family's
   data sheet (verify with pic-docs).
6. Regression on 16F17146 and 16F18877 under `mdb`; hardware smoke tests (GPIO, UART, EEPROM round-trip,
   timer interrupt via the documented `__interrupt(0)`).

*Exit:* regression on 16F17146/16F18877 at the classic-part pass rate. Hardware smoke tests pass.

### Phase 4: PIC18 device model refactor (no behaviour change)

Make the memory model data-driven before adding new classes, so that class-L output stays identical
byte for byte.

1. Extend `PIC16_device` (`src/pic16/device.h:63`) with `accessRamLo/Hi`, `accessSfrLo/Hi`, `sfrLo/Hi`,
   a GPR sector list, `bsrBits`, `hasMOVFFL`, `lfsrBits`, `nIvt`, `intconName`, `nvmType`,
   `eepromBase/Size`, `stackDepth`. Note the struct-copy trick for `using` at `device.c:722`
   (fields between `RAMsize` and `next` are memcpy'd); keep new fields in that range.
2. Parse the new keywords in `device.c`. Defaults equal the current legacy values.
3. Replace `IDX_*` constants (`ralloc.h:129–192`) with a per-device core-SFR table filled at device init:
   address = `accessSfrBase | low_byte` for STATUS/WREG/BSR/FSRx/PROD/TOS/TBLPTR/PCLATx (same low byte
   in every class, §3.1). INTCON/INTCON0 and NVM registers are looked up by name. Move `GPSIMIO` out
   of SFR space (or make it a debug-only, per-device option).
4. One set of helpers in `device.c`, used everywhere:
   * `pic16_isAccessAddr(addr)`: replaces `ralloc.c:924–926`.
   * `pic16_accessOffset(addr)`.
   * `pic16_isSfrAddr(addr)`, `pic16_bankOf(addr)`: replace the `0xF00 + split` checks in `main.c:288–300`.
5. Data placement in `glue.c`: emit sections for the device's real GPR sectors and access-RAM range
   instead of assuming GPR = `0 … RAMsize-1`.
6. Verify: byte-for-byte `.asm` diff of the regression corpus before/after for 18F4620, 18F45K22,
   18F26J50 (both emitters), plus regression unchanged.

*Exit:* zero diffs in generated asm for class-L devices.

### Phase 5: Class L+ (K40, Q10)

1. Generated device entries/headers for K40 and Q10. `pic18fregs.h` chain extended.
2. Non-access SFRs (below 0xF60) are banked; check that the BANKSEL insertion and the `--obanksel`
   optimiser (`pcode.c:6951–7008, 8688+`) treat them so via the Phase 4 helpers.
3. **Fix `crt0i.c:105–106`**: the raw `0xa6` EECON1 writes must be conditional on `nvmType == eecon`.
   On NVMCON parts, TBLRD reads program memory without that setup; confirm in DS40002043 (Q10) and the K40
   sheet before removing it. Do the same for the `crt0.c` variants. The documented `--use-crt=`/`--no-crt`
   behaviour is unchanged; the driver picks the default crt per NVM class.
4. NVM library for `NVMCON0/1`, `NVMADRL/H/U`, `NVMDATL` (EEPROM at 0x310000), unlock sequences from
   DS40002043 and the K40 data sheet. `__eeprom` generic-pointer paths (`eeprom*_gptr*.c`) per class.
5. Config words 0x300000–0x30000B from the generator, through the documented `#pragma config`.

*Exit:* 18F27Q10 and 18F47K40 pass the regression under `mdb`.

### Phase 6: Class K (K42/K83) and class Q codegen

1. **New instructions** in `src/pic16/pcode.c` / `pcode.h`: `MOVFFL` (3 words; flow analysis and
   `pcodepeep.c` size accounting). `MOVSFL` only if XINST is supported on these parts. Check that the
   `MOVLB` operand and the BANKSEL insertion/optimiser handle banks 16–63 when `bsrBits == 6`.
2. **Long moves:** one helper `pic16_emitMove(src, dst)` choosing `MOVFF` (both ≤ 0xFFF), `MOVFFL`
   (device has it), or `MOVF`/`MOVWF` with BANKSEL when W is free. Route all ~41 `POC_MOVFF` emission
   sites in `gen.c`, `genarith.c`, `genutils.c` through it. Watch the ISR prologue/epilogue and the
   `PCLATH/PCLATU` and `TOS` sequences, where W is live.
3. **LFSR 14-bit:** remove the 12-bit truncation (`gen.c:9070–9077`, `pcode.c:4134–4141` →
   `newpCodeOpLit14`); keep the 12-bit check only for `lfsrBits == 12`.
4. **Pointers:** same 3-byte generic pointer format as documented. The data variant simply carries 14
   address bits (manual cell update, §5.1). Check `gptrget*/gptrput*`, `memcpy*`, `memset`, and the
   stack/frame code (FSR1/FSR2, both documented stack models).
5. **Access bank:** use `pic16_accessOffset()` everywhere an `a=0` operand is emitted. Review library
   inline asm that hard-codes `, 0`/`, a` on non-core SFRs.
6. **Interrupt control:** `INTCON` → device's `intconName` in `gen.c:3345–3356` (GIE is still bit 7,
   DS40002214G §11.13.1).
7. **Stack:** documented `#pragma stack` and stack models unchanged. The stack is placed in GPR (not
   access RAM). Checks use the Phase 4 helpers.
8. **Startup:** class-K/Q `crt0*` (no EECON1; 14-bit `LFSR`; 14-bit init loops).
9. **XINST:** `--extended` keeps its documented meaning. On K/Q parts it is rejected with a clear error
   in the first pass. The `XINST=OFF` warning at `glue.c:1785` is driven by device data.
10. **Interrupts:** the documented `__interrupt(1|2)` works unchanged in compatibility mode
    (`MVECEN=OFF`, vectors 0x08/0x18 per DS40002214G §11.3.3). The generated default config sets
    `MVECEN=OFF` unless the user overrides it.

*Exit:* regression under `mdb` for 18F27K42, 18F16Q41, 18F57Q43, 18F27Q83 at the class-L pass rate;
hardware smoke test on the 18F16Q41 Curiosity Nano with a timer ISR via `__interrupt(1)`.

### Phase 7: Vectored interrupts (`MVECEN = ON`), additive only

Keep `__interrupt(n)` exactly as documented. Add:

1. `#pragma ivt <IRQ_name|number> <function>` (repeatable) plus `#pragma ivt default <function>`. The
   function is declared with the documented "n omitted" form, `void f(void) __interrupt`, which already
   produces an ISR not tied to a vector. `IRQ_<name>` macros come from the generated headers.
2. Emit the IVT when any `#pragma ivt` is present (or `#pragma config MVECEN=ON` is seen, detected like
   `has_xinst_config`). The table has one 16-bit word per vector containing `ISR >> 2` (DS40002214G
   §11.3.2). Unused entries go to the default handler. ISRs are aligned to 4 bytes.
3. IVTBASE: default 0x000008. The documented `--ivt-loc=n` relocates it, the same meaning it has today
   for bootloaders. Write IVTBASE at startup when it is not the default (unlock sequence DS40002214G
   §11.3.4).
4. Low-priority ISRs never use `RETFIE FAST`.

*Exit:* a test with three vectored ISRs (timer, UART RX, default) passes under `mdb` and on hardware.

### Phase 8: Libraries

1. NVM (EEPROM/PFM) for every NVM class (Phases 3, 5).
2. Streams (`strmusart.c`, `strmmssp.c`; manual §Standard I/O Streams): keep the documented stream
   names and API. K42/Q UART and SPI/I2C register names differ, so add per-class implementations
   behind the same symbols.
3. `libio` (legacy peripheral library): unchanged for old parts; new parts are added to
   `libio/*.ignore` as the manual's "Adding New Devices" step already describes.
4. `#pragma library c|math|io|debug` resolves to the same documented library names.

### Phase 9: Second-source check with pic-as

Before replacing the assembler, freeze the behaviour: the full regression on all target devices,
hardware smoke tests, and a listing of every instruction form the compiler and libraries use. The
listing comes from `pic-as` listings and is the oracle for Phase 10.

### Phase 10: SDCC-native assembler and linker (`sdas`/`sdld`)

1. New `sdcc/sdas/aspic14` and `sdcc/sdas/aspic18` on the asxxxx core (`sdas/asxxsrc`), modelled on
   the existing `aspdk*` small-MCU targets. Instruction tables generated from data-sheet opcode tables
   (DS40002214G §45.1, DS40002343F §41.2) and checked against the pic-as oracle.
2. `sdld` relocations needed beyond the usual: bank select (address → BSR bits, 4 or 6 bits; PIC16
   address >> 7), access-bank offset with range check, PCLATH page bits (PIC14), 21-bit `CALL`/`GOTO`
   targets split over two words, `MOVFFL`'s 14-bit fields spread across three words, PIC18 word
   alignment and PIC14 word addressing.
3. Device memory maps from the Phase 1 generator become sdld area definitions. Config words and idlocs
   are emitted as data at their documented addresses.
4. Third emitter `--asm=sdas` (asxxxx syntax). The driver keeps the documented file names: `.asm` in,
   `.o` objects, `.lib` libraries (`sdar`), `.hex` out.
5. Gate: regression parity with the pic-as build on all devices; byte-identical hex for a corpus of
   test programs (same placement rules) or, where placement legitimately differs, identical
   instruction encodings per the oracle listing.
6. Switch the default to sdas. pic-as stays available through `--asm=`/`--link=`, as the manual already
   documents for external assemblers.

*Exit:* `sdcc -mpic16 -p18f16q41 foo.c` and `sdcc -mpic14 -p16f17146 foo.c` build and pass the
regression with no Microchip tool installed (the MPLAB simulator remains the test runner).

### Phase 11: Optimisation (after correctness)

Starting point, measured in Phase 0 (`tests/size/README.md`): on three portable programs SDCC uses
**3.2–3.5× the flash of XC8 -Os on PIC18** (18F45K22) and **2.5–2.8× on PIC16** (16F18345), and
4.5–7× (PIC18) and 1.4–3× (PIC16) the RAM. The existing options (`--optimize-cmp --optimize-df
--obanksel=2`) save 2–5%; `--opt-code-size` changed nothing on `kernels.c` (pic16). Items, in suggested order (cheapest and safest first):

1. **Stack sizing from the call graph.** The pic16 port reserves a 256-byte software stack by
   default; most of SDCC's RAM figure is that reservation (`kernels.c`: 332 → 108 bytes with
   `#pragma stack 0x100 32`). Compute the worst-case depth from the call graph (the `--calltree`
   machinery) and reserve that, with a margin for indirect calls and ISRs. The documented
   `#pragma stack` keeps overriding it.
2. **Peephole and local fixes** seen in the generated code: XOR/IOR/ADD with a byte known to be zero,
   the same shift computed in both arms of a conditional, a loop counter copied to a temporary
   before `DECF`. Each is a few bytes, but they recur in every function. No ABI change.
3. **Pointer-space inference.** An unqualified pointer is a 3-byte generic pointer, read through
   `__gptrload`/`__gptrget*` library calls for every access. `const __data uint8_t *` instead took
   `kernels.c` from 996 to 834 bytes (16%). Infer `__data`/`__code` where a function's pointer
   arguments provably point into one space (within a translation unit), and add an opt-in option
   that makes unqualified pointers data pointers. The documented 3-byte generic pointer stays the
   default.
4. **Static (overlaid) frames for non-reentrant functions.** Every pic16 function pushes and pops
   the pseudo-registers it uses (`crc16`: 9 registers, 72 of 196 bytes) and reads its arguments
   from the software stack (6 bytes of code per argument byte). XC8 instead gives each function a
   fixed RAM frame, overlaid by call-graph analysis. This is the largest single gain for flash, RAM
   and speed, and the largest job. It changes the documented calling convention (software stack,
   FSR1 = stack pointer, FSR2 = frame pointer; §5 rule 7), so it must be **opt-in** (new option or
   pragma; §5 rule 8), keep the stack convention for `__reentrant` functions, function pointers and
   ISRs, and needs library builds for both conventions.
5. ISR prologue/epilogue: skip software saves of registers the VIC already saves in hardware (check the
   register list in DS40002214G §11.6 / Fig. 11-6 and `SHADCON`). The documented "registers saved" list
   stays true, because the registers are still saved, just by hardware.
6. BANKSEL optimiser for 64 banks and for the split access bank on Q-class.
7. Prefer access-RAM placement of hot temporaries (0x500–0x55F on Q).
8. PIC14: linear-FSR access for large structs instead of repeated BANKSELs; then the pic14 items
   from the same analysis (pic14 was measured at 2.5–2.8× XC8 but its code not yet examined).

Each item is measured with `tools/size-bench.py` and must keep the regression green on every device.
The benchmark grows with real programs (the hardware smoke tests, a bootloader-sized program) as they
appear.

### Phase 12: Documentation and release

* Apply exactly the edits in §5.1. Any extra rewrite needs a reason recorded in the commit message.
* Device lists regenerated from `-plist`/`-phelp` output.
* `ChangeLog` entries per phase.
* Optional: offer the generator, model refactor and sdas targets upstream (separate decision).

---

## 8. Testing strategy

| Layer | Tool | Devices |
|---|---|---|
| Baseline (existing) | `support/regression` + gputils/gpsim | 18F4620, 16F877A/16F1939: reference for Phase 2 parity |
| Regression, all phases | `support/regression` + mailbox ports run by `tools/run-sim.py` under picsim or `mdb` (Phase 0.4) | old parts above + 16F17146, 16F18877, 18F27Q10, 18F47K40, 18F27K42, 18F16Q41, 18F57Q43, 18F27Q83 |
| Generated asm diff | Before/after `.asm` for class L | Phase 4 gate |
| Code/data size | `tools/size-bench.py` against `tests/size/baseline.tsv`, XC8 -O2/-Os as yardstick | Every phase; 18F45K22, 16F18345 now, new parts as they become buildable |
| Encoding oracle | pic-as listing vs. aspic14/aspic18 output; data-sheet opcode tables | Phase 10 gate: every instruction form incl. MOVFFL, 6-bit MOVLB, 14-bit LFSR, banks 16–63 |
| Startup / NVM / interrupts | Targeted C tests under `mdb` | Each NVM class, both IVT modes |
| Manual examples | Every code example in the PIC14/PIC16 chapters compiled for an old and a new part | Phase 12 gate: documented behaviour still holds |
| Hardware smoke | PIC18F16Q41 CNANO, PIC16F17146 board | GPIO, UART, timer ISR, EEPROM round-trip |

---

## 9. Risks and open questions

1. **pic-as dependency** (Stage 1): proprietary, version drift. Pin and record versions: XC8 v4.00,
   MPLAB X v6.35 (`mdb`), PIC18F-Q DFP 1.31.492, PIC16F1xxxx DFP 1.32.471, PIC18F-K DFP 1.17.312,
   PIC18Fxxxx DFP 1.8.178 (recorded in Phase 0; `tools/find-dfp.sh` picks the newest installed
   pack per part). Re-run the regression when any of them changes.
2. **Overlay/shared data in pic-as** (`udata_ovr`, `udata_shr`, absolute data) must map cleanly, or the
   documented `--preplace-udata-with` keywords lose meaning. Confirm in Phase 2 step 1.
3. **Inline assembler** in user code (`__asm … __endasm`) was gpasm syntax. Keep a common subset working
   on all emitters and document the subset (an addition to the manual, not a rewrite).
4. **sdld relocation work** (Phase 10) is the largest single item. The pic-as oracle keeps it testable.
5. **Simulators for K/Q parts.** `mdb` is proprietary but free and models every part. picsim
   (MIT, the project owner's own) models the Q41 family, 27Q10 and several new PIC16 families,
   and is cross-checked against `mdb`. K40/K42/K83/Q43/Q83 are `mdb`-only for now.
6. **W liveness around long moves**: prefer `MOVFFL` on every K/Q part (all have it).
7. **Three-word instructions** (`MOVFFL`) after skips: the 2nd/3rd words are `1111 …` (NOP-like) so a
   skip lands safely (DS40002214G §7.4.3, p.31–32). Flow analysis and peephole size accounting must
   count 3 words.
8. **Errata**: check DS80000901 (Q41), DS80000832 (Q10), DS80001009 (16F17146) with pic-docs before
   finalising NVM and interrupt code.
9. **Licensing** of EDC-derived output: keep it in `non-free/`, as the manual already explains.
10. **Upstream drift**: snapshot r17356. Keep changes in small, rebasable commits.

---

## 10. Suggested order and rough size

| Phase | Depends on | Relative size |
|---|---|---|
| 0 Baseline + mdb harness | — | M |
| 1 EDC generator | 0 | L |
| 2 pic-as backend (old devices) | 0, 1d | L |
| 3 PIC16 enhanced mid-range | 1, 2 | M |
| 4 PIC18 model refactor | 2 | M |
| 5 Class L+ (K40/Q10) | 1, 4 | S–M |
| 6 Class K/Q codegen | 1, 4 | L |
| 7 Vectored interrupts | 6 | M |
| 8 Libraries | 5, 6 | M |
| 9 Freeze + oracle listings | 3–8 | S |
| 10 sdas/sdld (aspic14/aspic18) | 9 | L–XL |
| 11 Optimisation | 6–8 | open-ended |
| 12 Docs (per §5.1) | all | S |

The first user-visible results: Phase 2 (same SDCC, new assembler, old parts), then Phase 3 (modern PIC16,
e.g. 16F17146), Phase 5 (Q10/K40) and Phase 6 (Q41/Q43/K42). The fully FOSS toolchain arrives with
Phase 10.
