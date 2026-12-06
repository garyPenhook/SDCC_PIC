#!/usr/bin/env python3
"""Run a PIC program in a simulator and print what it wrote to its RAM mailbox.

Mailbox protocol (tests/harness/README.md):
  _mailbox           char buffer the program writes its output into, NUL-terminated
  _mailbox_ovf       optional byte; non-zero when output did not fit in the buffer
  _mailbox_tail      optional ring (--tail-size bytes) of the output written after an overflow
  _mailbox_tail_pos  its next write position; printed after the truncation notice
  _exit              code label the program reaches when it is done (it then spins there)

Simulators:
  picsim  basil-sim from the picsim project (SDCC_PIC_PICSIM, PATH, or ~/apps/picsim):
          fast; models the parts in its devices/ folder
  mdb     MPLAB X simulator through mdb: slow to start (~30-60 s), models every part

Exit status: 0 the program reached _exit; 1 it did not (timeout, cycle limit, error);
2 bad arguments or missing symbols. On failure a "--- FAIL:" line is printed on stdout so
SDCC's regression framework records it.

Symbols come from a pic-as .sym file (name addr size class space ...) or a gplink .map
file, found next to the program unless --symbols is given.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

SDCC_PIC_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fail(msg, code=1):
    print(f'--- FAIL: "{msg}"')
    print(f"run-sim: {msg}", file=sys.stderr)
    sys.exit(code)


# ---------------------------------------------------------------- symbols

def read_pic_as_sym(path):
    """pic-as .sym: 'name hexaddr size class space [flags]'. space 0 = code, 1 = data."""
    syms = {}
    with open(path) as f:
        for line in f:
            p = line.split()
            if len(p) >= 5 and re.fullmatch(r"[0-9A-Fa-f]+", p[1]):
                syms[p[0]] = (int(p[1], 16), "code" if p[4] == "0" else "data")
    return syms


def read_gplink_map(path):
    """gplink .map symbol table: 'name  0xADDR  program|data  static|extern  file'."""
    syms = {}
    with open(path) as f:
        for line in f:
            m = re.match(r"\s*(\S+)\s+0x([0-9A-Fa-f]+)\s+(program|data)\s+(\S+)", line)
            if m:
                syms[m.group(1)] = (int(m.group(2), 16), "code" if m.group(3) == "program" else "data")
    return syms


def load_symbols(program, explicit):
    if explicit:
        cands = [explicit]
    else:
        base = os.path.splitext(program)[0]
        cands = [base + ".sym", base + ".map"]
    for c in cands:
        if os.path.isfile(c):
            syms = read_pic_as_sym(c) if c.endswith(".sym") else read_gplink_map(c)
            if syms:
                return syms, c
    fail(f"no symbol file found (tried {', '.join(cands)})", 2)


# ---------------------------------------------------------------- simulators

def find_basil_sim():
    for c in (os.environ.get("SDCC_PIC_PICSIM"),
              shutil.which("basil-sim"),
              os.path.expanduser("~/apps/picsim/target/release/basil-sim")):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    fail("basil-sim not found (set SDCC_PIC_PICSIM)", 2)


def mailbox_ranges(part, addr, size):
    """Data-memory ranges (addr, length) that hold the mailbox, in text order.

    On the 14-bit enhanced core a buffer may run through linear data memory: FSR addresses
    0x2000 + 80*b + i are GPR byte i (0..79) of bank b, at b*0x80 + 0x20 + i, and the
    linear region continues from one bank's GPR block into the next (DS40001795K
    section 4.5.2, p.62; DS40002343F section 9.6.2). The mailbox symbol may be the banked
    address of its first byte or its linear address. On PIC18 memory is flat.
    """
    if not re.match(r"(16|12)L?F", part):
        return [(addr, size)]
    if addr >= 0x2000:
        lin = addr - 0x2000
    else:
        bank, off = addr >> 7, (addr & 0x7F) - 0x20
        if not 0 <= off < 80:
            return [(addr, size)]           # common RAM or similar: plain range
        lin = bank * 80 + off
    ranges = []
    while size > 0:
        bank, off = divmod(lin, 80)
        n = min(size, 80 - off)
        ranges.append((bank * 0x80 + 0x20 + off, n))
        lin += n
        size -= n
    return ranges


def run_picsim(args, program, exit_addr, reads):
    """Run to _exit, then return the bytes of each (addr, length) in reads."""
    sim = find_basil_sim()
    with tempfile.TemporaryDirectory() as tmp:
        # basil-sim reads symbols from a listing: ';SYM name 0xADDR' (code), 'name equ 0xADDR' (data).
        symfile = os.path.join(tmp, "syms.S")
        with open(symfile, "w") as f:
            f.write(f";SYM _exit 0x{exit_addr:X}\n")
        items = [f"0x{a:X}:{n}" for a, n in reads]
        cmd = [sim, program, "--device", args.part, "--asm", symfile, "--until", "_exit",
               "--max-cycles", str(args.max_cycles), "--dump", ",".join(items)]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired:
            fail(f"picsim timed out after {args.timeout} s")
    if args.verbose:
        sys.stderr.write(p.stdout + p.stderr)

    # Report: 'stop: Halt ...' when --until was reached, then one 'name = value  (HH HH ...)'
    # line per --dump item, in the order given.
    reached = p.returncode == 0 and re.search(r"^stop: Halt\b", p.stdout, re.M)
    if not reached:
        stop = re.search(r"^stop: .*$", p.stdout, re.M)
        fail(f"_exit not reached (picsim exit {p.returncode}: "
             f"{stop.group(0) if stop else p.stderr.strip()[:200]})")
    dumps = [bytes(int(b, 16) for b in m.group(1).split())
             for m in re.finditer(r"^\S+ = .*?\(([0-9A-Fa-f ]+)\)\s*$", p.stdout, re.M)]
    if len(dumps) != len(items) or any(len(d) != n for d, (_, n) in zip(dumps, reads)):
        fail(f"picsim printed {len(dumps)} dumps, expected {len(items)}")
    return dumps


def run_mdb(args, program, exit_addr, reads):
    """Run to _exit, then return the bytes of each (addr, length) in reads."""
    mdb = os.environ.get("SDCC_PIC_MDB") or shutil.which("mdb")
    if not mdb:
        fail("mdb not found (set SDCC_PIC_MDB)", 2)
    lines = [
        f"Device PIC{args.part}",
        "Hwtool SIM",
        f'Program "{os.path.abspath(program)}"',
        f"Break *0x{exit_addr:X}",
        "Run",
        f"Wait {args.timeout * 1000}",
    ]
    lines += [f"x /r{n}xb 0x{a:X}" for a, n in reads]
    lines.append("Quit")
    with tempfile.TemporaryDirectory() as tmp:
        script = os.path.join(tmp, "run.mdb")
        with open(script, "w") as f:
            f.write("\n".join(lines) + "\n")
        try:
            # mdb's own start-up (~30-60 s) comes on top of the program's run time.
            # One stream: mdb echoes commands and prints results on different streams, and
            # the parser below needs each echo next to its output.
            p = subprocess.run([mdb, script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, timeout=args.timeout + 240, cwd=tmp)
        except subprocess.TimeoutExpired:
            fail("mdb did not finish")
    out = p.stdout
    if args.verbose:
        sys.stderr.write(out)

    m = re.search(r"Stop at\s*\n\s*address:\s*0x([0-9A-Fa-f]+)", out)
    if not m or int(m.group(1), 16) != exit_addr:
        fail(f"_exit not reached under mdb ({'stopped at 0x' + m.group(1) if m else 'no halt'})")

    def examine(addr, count):
        # The command is echoed, then rows of 2-digit hex bytes.
        cmd = re.escape(f"x /r{count}xb 0x{addr:X}")
        m = re.search(cmd + r"\s*\n((?:\s*[0-9A-Fa-f]{2}\b)+)", out)
        if not m:
            fail(f"mdb printed no memory for 0x{addr:X}")
        vals = [int(b, 16) for b in m.group(1).split()][:count]
        if len(vals) != count:
            fail(f"mdb printed {len(vals)} bytes for 0x{addr:X}, expected {count}")
        return bytes(vals)

    return [examine(a, n) for a, n in reads]


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("program", help="the .hex to run (symbols are looked up beside it)")
    ap.add_argument("--sim", choices=("picsim", "mdb"), default=os.environ.get("SDCC_PIC_SIM", "picsim"))
    ap.add_argument("--part", default=os.environ.get("SDCC_PIC_PART"), help="e.g. 18F16Q41, 16F17146")
    ap.add_argument("--symbols", help="pic-as .sym or gplink .map (default: beside the program)")
    ap.add_argument("--mailbox-size", type=int, default=512)
    ap.add_argument("--tail-size", type=int, default=128, help="size of _mailbox_tail, if the program has one")
    ap.add_argument("--max-cycles", type=int, default=200_000_000, help="picsim cycle limit")
    ap.add_argument("--timeout", type=int, default=120, help="seconds of program run time")
    ap.add_argument("-v", "--verbose", action="store_true", help="copy the simulator's output to stderr")
    args = ap.parse_args()
    if not args.part:
        fail("--part (or SDCC_PIC_PART) is required", 2)
    args.part = args.part.upper().removeprefix("PIC")

    syms, symfile = load_symbols(args.program, args.symbols)
    for need in ("_exit", "_mailbox"):
        if need not in syms:
            fail(f"symbol {need} not found in {symfile}", 2)
    exit_addr, kind = syms["_exit"]
    if kind != "code":
        fail(f"_exit in {symfile} is not a code symbol", 2)
    def data(name):
        return syms[name][0] if name in syms else None

    # What to read after the run, in order: the mailbox (possibly several bank blocks), then the
    # optional overflow flag, overflow tail ring and its write position.
    parts = [("mailbox", mailbox_ranges(args.part, data("_mailbox"), args.mailbox_size))]
    if data("_mailbox_ovf") is not None:
        parts.append(("ovf", [(data("_mailbox_ovf"), 1)]))
        if data("_mailbox_tail") is not None and data("_mailbox_tail_pos") is not None:
            parts.append(("tail", mailbox_ranges(args.part, data("_mailbox_tail"), args.tail_size)))
            parts.append(("tail_pos", [(data("_mailbox_tail_pos"), 1)]))
    reads = [r for _, rs in parts for r in rs]

    run = run_picsim if args.sim == "picsim" else run_mdb
    got = iter(run(args, args.program, exit_addr, reads))
    mem = {name: b"".join(next(got) for _ in rs) for name, rs in parts}

    text = mem["mailbox"].split(b"\0", 1)[0].decode("latin-1")
    sys.stdout.write(text)
    if mem.get("ovf", b"\0")[0]:
        if text and not text.endswith("\n"):
            sys.stdout.write("\n")
        print('--- FAIL: "mailbox overflow: output was truncated"')
        if "tail" in mem:
            print(tail_text(mem["tail"], mem["tail_pos"][0]), end="")
    sys.exit(0)


def tail_text(ring, pos):
    """The overflow ring in write order. Unwritten bytes are NUL (the program clears the ring);
    if the ring has wrapped (no NUL left) its oldest line is partial and is dropped."""
    pos %= len(ring)
    data = ring[pos:] + ring[:pos]
    if b"\0" in data:
        data = data.replace(b"\0", b"")
    else:
        data = data.split(b"\n", 1)[1] if b"\n" in data else b""
    return data.decode("latin-1")


if __name__ == "__main__":
    main()
