# Simulator test harness

Programs report results through a **RAM mailbox** instead of a UART, so the same test runs on any
simulator that can stop at a code address and read data memory. That lets the regression suite run
on the parts gpsim does not model (PLAN.md Phase 0.4).

## Mailbox protocol

| Symbol | Kind | Meaning |
|---|---|---|
| `_mailbox` | data | Text buffer. The program keeps it NUL-terminated after every character |
| `_mailbox_ovf` | data, optional | Non-zero when a character did not fit in the buffer |
| `_mailbox_tail` | data, optional | Ring (power-of-two size, `--tail-size`) of the characters written after an overflow; cleared at start |
| `_mailbox_tail_pos` | data, optional | Next write position in the ring |
| `_exit` | code | Reached when the program is done; it spins there |

The runner stops the simulator at `_exit`, reads the buffer up to the first NUL and prints it on
stdout. If `_mailbox_ovf` is set it adds a `--- FAIL` line and then the tail ring in write order
(dropping its oldest line if the ring wrapped), so the final `--- Summary` line survives an
overflow. If `_exit` is not reached it prints a `--- FAIL` line and exits with status 1. SDCC's
regression framework reads both; its counts come only from the `--- Summary` line.

The regression ports' `_putchar` also drops the `Running <test>` lines the generated suites print
for every test function (nothing reads them; only `--- Running:`, `--- FAIL` and `--- Summary` are
parsed). That leaves the buffer for failure messages.

On the 14-bit enhanced core one bank has only 80 bytes of GPR. A larger mailbox runs through
**linear data memory**: linear address 0x2000 + 80·b + i is GPR byte i of bank b, and the
region continues from one bank's GPR block into the next (DS40001795K §4.5.2, p.62;
DS40002343F §9.6.2). The runner reads the bank blocks in that order. `_mailbox` may be the banked
address of the first byte or its linear address.

## Tools

| Tool | Purpose |
|---|---|
| `tools/run-sim.py` | Runner. `--sim picsim` (default) or `--sim mdb`, `--part`, `--mailbox-size`, `--tail-size`, `--max-cycles`, `--timeout` |
| `tools/pic-as-build.sh PART file.S` | Assemble and link a stand-alone pic-as program into `build/harness/PART/` |
| `tools/find-dfp.sh PART` | Newest installed device pack that has the part (for `-mdfp`) |

Symbols come from the `.sym` file pic-as writes, or the `.map` file gplink writes with `-m`,
found beside the `.hex`.

### Simulators

| | picsim (`~/apps/picsim`, `basil-sim`) | MPLAB X simulator (`mdb`) |
|---|---|---|
| Speed | ~0.1 s per program | ~30–60 s start-up per program |
| Parts | those in picsim's `devices/` (18F16Q41 family, 18F27Q10, K22, 16F171xx, 16F152xx, 16F131xx/132xx, 16F180x6, 16F183xx) | every part in the installed DFPs |
| Role | Day-to-day runs | Reference, and parts picsim lacks (K40, K42, K83, Q43, Q83, …) |

Overrides: `SDCC_PIC_PICSIM` (path to `basil-sim`), `SDCC_PIC_MDB` (path to `mdb`).

## Hello mailbox (Phase 0 exit check)

Hand-written pic-as programs for the two Phase 3/6 reference parts:

```sh
tools/pic-as-build.sh 18F16Q41 tests/harness/hello/hello_q41.S
tools/run-sim.py --sim mdb --part 18F16Q41 --mailbox-size 32 build/harness/18F16Q41/hello_q41.hex
tools/pic-as-build.sh 16F17146 tests/harness/hello/hello_17146.S
tools/run-sim.py --sim mdb --part 16F17146 --mailbox-size 32 build/harness/16F17146/hello_17146.hex
```

Each prints `hello mailbox`, under both `--sim picsim` and `--sim mdb`.

## Regression ports

`sdcc/support/regression/ports/pic16-mbox` and `pic14-mbox` run SDCC's regression suite with the
mailbox support code. They are proven now on parts that today's SDCC + gputils can build for
*and* both simulators model: **18F46K22** (pic16) and **16F18345** (pic14). The new-device ports
(18F16Q41, 16F17146, …) differ only in part name and assembler, and are added in Phases 2, 3 and 6
once SDCC can target those parts.

```sh
. tools/env.sh
make -C build/support/regression test-pic16-mbox                      # 18F46K22, picsim
make -C build/support/regression test-pic14-mbox SDCC_PIC_SIM=mdb     # 16F18345, mdb
```

Both ports keep all their data at fixed addresses, none in relocatable RAM. The stock ports'
`support.c` has none, and some tests write fixed addresses without reserving them (`bug2729218.c`
writes 0xF0–0xF1), so the tests' own data has to be laid out as in the stock ports.

| Port | Mailbox | Tail ring and variables |
|---|---|---|
| pic16-mbox (18F46K22) | 0xD00–0xEFF (512 bytes) | 0xC78–0xCFF |
| pic14-mbox (16F18345) | GPR blocks of banks 7–10 (320 bytes), written through FSR1 in linear memory | GPR block of bank 11 |

Nothing in the pic14 compiler or its libraries uses FSR1. On pic16 the range also avoids the
stack (0x200–0x2FE) and 0x300/0x304, which the `bitfields-*` tests take with `__at`.
