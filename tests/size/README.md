# Size benchmark

Flash and RAM used by SDCC on a fixed set of programs, with XC8 as the yardstick. Every phase
checks it (PLAN.md §7), so that work on correctness does not quietly make code larger, and
Phase 11 starts from numbers.

| Program | What it exercises |
|---|---|
| `kernels.c` | CRC-16 over a generic pointer, a struct-array walk, an indexed store loop, signed clamping |
| `fixmath.c` | 16/32-bit multiply and divide, integer square root, Q8.8 multiply, an IIR filter, BCD |
| `textproto.c` | A UART-style command parser: state machine, string tables, decimal formatting |

The programs are portable C with no device headers, so the same source builds for every target.

## Running

```sh
. tools/env.sh
tools/size-bench.py                                  # table
tools/size-bench.py --compare tests/size/baseline.tsv  # change against the stored reference;
                                                       # exit 1 if any SDCC row grew
tools/size-bench.py --write tests/size/baseline.tsv    # replace the reference (say why in the commit)
```

Targets: SDCC `pic16` on 18F45K22 (flags `default`, and `opt` = `--optimize-cmp --optimize-df
--obanksel=2`), SDCC `pic14` on 16F18345, and XC8 v4.00 at `-O2` and `-Os` on the same parts.
Flash is in bytes on PIC18 and words on PIC16. RAM is bytes of general-purpose RAM, including
SDCC's software-stack reservation and excluding the SFR placeholder sections of SDCC's device
libraries. The `x XC8` column is SDCC flash divided by XC8's best (`-Os`).

## Reference (2026-12-06, before any compiler change)

| Program | Target | SDCC default | SDCC opt | XC8 -O2 | XC8 -Os | SDCC / XC8 -Os | RAM SDCC / XC8 |
|---|---|---|---|---|---|---|---|
| kernels | pic16 (B) | 1042 | 992 | 312 | 298 | 3.3–3.5× | 333 / 74 |
| fixmath | pic16 (B) | 3334 | 3272 | 1098 | 1006 | 3.3× | 314 / 46 |
| textproto | pic16 (B) | 2324 | 2238 | 774 | 706 | 3.2–3.3× | 304 / 42 |
| kernels | pic14 (words) | 440 | — | 205 | 175 | 2.5× | 109 / 76 |
| fixmath | pic14 (words) | 1571 | — | 644 | 562 | 2.8× | 144 / 48 |
| textproto | pic14 (words) | 1187 | — | 496 | 440 | 2.7× | 124 / 45 |

`baseline.tsv` holds the same numbers in machine-readable form. On pic16, 256 bytes of each RAM
figure is the default software-stack reservation.

## Where SDCC's size goes (pic16 `kernels.c`, `crc16`)

* **Register saving.** The function pushes and pops the 9 pseudo-registers it uses, `r0x00`–`r0x08`
  (`MOVFF rX, POSTDEC1` / `MOVFF PREINC1, rX`): 72 of its 196 bytes. Arguments come from the
  software stack (`MOVLW n` + `MOVFF PLUSW2, rX`, 6 bytes per argument byte).
* **Generic pointers.** `const uint8_t *p` is a 3-byte pointer read by `__gptrload` +
  `__gptrget1` calls for every byte. Declaring it `const __data uint8_t *p` takes the whole
  program from 996 to 834 bytes (`opt` flags).
* **Stack reservation.** The default stack takes 256 bytes of RAM. Adding `#pragma stack 0x100 32`
  (on top of the `__data` change) takes RAM from 332 to 108 bytes.
* **Local waste.** XOR with a high byte known to be zero, the same shift computed in both arms of
  a conditional, a loop counter copied before it is decremented.

These are the Phase 11 items in PLAN.md.
