#!/usr/bin/env python3
"""Code- and data-size benchmark: SDCC (pic14/pic16) against XC8 on the programs in tests/size/.

Usage:
  tools/size-bench.py                       print the table
  tools/size-bench.py --write FILE          also save it as TSV (e.g. tests/size/baseline.tsv)
  tools/size-bench.py --compare FILE        print the change against a saved TSV; exit 1 if any
                                            SDCC row grew
  tools/size-bench.py --no-xc8              SDCC rows only

Flash is in the device's program-memory unit: bytes on PIC18, words on PIC16. RAM is bytes of
general-purpose RAM the program occupies, including SDCC's software stack reservation, excluding
the SFR placeholder sections SDCC's device libraries define (ustat_pic18f*, UD_abs_pic16f*;
a user file's own ustat_<file>_* sections, such as a #pragma stack, are counted).

Needs: tools/build.sh done (with device libraries) and gputils on PATH (tools/env.sh); XC8 for
the reference rows (newest /opt/microchip/xc8/v*/bin/xc8-cc, or $SDCC_PIC_XC8).
"""

import argparse
import csv
import glob
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.environ.get("SDCC_PIC_BUILD", os.path.join(ROOT, "build"))
SRC = os.path.join(ROOT, "sdcc")
SIZE_DIR = os.path.join(ROOT, "tests", "size")
OUT = os.path.join(BUILD, "size")

# (target name, SDCC port, part, flash unit, libraries)
TARGETS = [
    ("pic16", "pic16", "18F45K22", "B", ["libsdcc.lib", "libc.lib", "libm.lib"]),
    ("pic14", "pic14", "16F18345", "words", ["libsdcce.lib", "libce.lib", "libme.lib"]),
]

# SDCC flag sets. "opt" = every documented size-relevant option the port has today.
SDCC_FLAGS = {
    "pic16": {"default": [], "opt": ["--optimize-cmp", "--optimize-df", "--obanksel=2"]},
    "pic14": {"default": []},
}
XC8_LEVELS = ["-O2", "-Os"]

FIELDS = ["program", "target", "part", "compiler", "flags", "flash", "unit", "ram"]


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def find_dfp(part):
    p = subprocess.run([os.path.join(ROOT, "tools", "find-dfp.sh"), part], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def find_xc8():
    if os.environ.get("SDCC_PIC_XC8"):
        return os.environ["SDCC_PIC_XC8"]
    found = sorted(glob.glob("/opt/microchip/xc8/v*/bin/xc8-cc"),
                   key=lambda p: [int(x) for x in re.findall(r"\d+", p.split("/xc8/")[1].split("/")[0])])
    return found[-1] if found else None


def gplink_sizes(map_path, port):
    """Flash (device unit) and RAM bytes from a gplink map's Section Info table."""
    text = open(map_path).read()
    table = text.split("Section Info", 1)[1].split("Program Memory Usage", 1)[0]
    code = ram = 0
    for m in re.finditer(r"^\s*(\S+)\s+(code|romdata|udata\S*|idata)\s+0x[0-9a-f]+\s+(program|data)\s+0x([0-9a-f]+)",
                         table, re.M):
        name, kind, where, size = m.group(1), m.group(2), m.group(3), int(m.group(4), 16)
        if where == "program":
            code += size
        elif not re.match(r"(ustat|UD_abs)_pic1[0-9]", name):  # device-library SFR placeholders
            ram += size
    return (code // 2 if port == "pic14" else code), ram


def build_sdcc(prog, target, port, part, libs, flagset, flags):
    out = os.path.join(OUT, f"sdcc-{target}-{flagset}", prog)
    os.makedirs(out, exist_ok=True)
    sdcc = os.path.join(BUILD, "bin", "sdcc")
    common = [f"-m{port}", f"-p{part.lower()}", "--use-non-free", "--nostdinc",
              f"-I{SRC}/device/include/{port}", f"-I{SRC}/device/non-free/include/{port}",
              f"-I{SRC}/device/include"] + flags
    rc, log = run([sdcc] + common + ["-c", os.path.join(SIZE_DIR, prog + ".c"), "-o", prog + ".o"], out)
    if rc == 0:
        rc, log2 = run([sdcc] + common + ["--nostdlib", f"-L{BUILD}/device/lib/build/{port}",
                                          f"-L{BUILD}/device/non-free/lib/build/{port}", "-Wl-m",
                                          prog + ".o"] + libs + ["-o", prog + ".hex"], out)
        log += log2
    map_path = os.path.join(out, prog + ".map")
    if rc != 0 or not os.path.isfile(map_path):
        sys.stderr.write(f"size-bench: SDCC {target} {flagset} {prog} failed:\n{log}\n")
        return None
    return gplink_sizes(map_path, port)


def build_xc8(xc8, prog, target, part, level):
    out = os.path.join(OUT, f"xc8-{target}{level}", prog)
    os.makedirs(out, exist_ok=True)
    dfp = find_dfp(part)
    cmd = [xc8, f"-mcpu={part}", level] + ([f"-mdfp={dfp}/xc8"] if dfp else []) + \
          [os.path.join(SIZE_DIR, prog + ".c"), "-o", prog + ".hex"]
    rc, log = run(cmd, out)
    flash = re.search(r"Program space\s+used\s+\w+h\s*\(\s*(\d+)\)", log)
    ram = re.search(r"Data space\s+used\s+\w+h\s*\(\s*(\d+)\)", log)
    if rc != 0 or not flash or not ram:
        sys.stderr.write(f"size-bench: XC8 {target} {level} {prog} failed:\n{log}\n")
        return None
    return int(flash.group(1)), int(ram.group(1))


def measure(with_xc8):
    progs = sorted(os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(SIZE_DIR, "*.c")))
    xc8 = find_xc8() if with_xc8 else None
    if with_xc8 and not xc8:
        sys.stderr.write("size-bench: XC8 not found; reference rows skipped\n")
    rows = []
    for prog in progs:
        for target, port, part, unit, libs in TARGETS:
            for flagset, flags in SDCC_FLAGS[port].items():
                r = build_sdcc(prog, target, port, part, libs, flagset, flags)
                if r:
                    rows.append(dict(program=prog, target=target, part=part, compiler="sdcc",
                                     flags=flagset, flash=r[0], unit=unit, ram=r[1]))
            if xc8:
                for level in XC8_LEVELS:
                    r = build_xc8(xc8, prog, target, part, level)
                    if r:
                        rows.append(dict(program=prog, target=target, part=part, compiler="xc8",
                                         flags=level, flash=r[0], unit=unit, ram=r[1]))
    return rows


def key(r):
    return (r["program"], r["target"], r["compiler"], r["flags"])


def print_table(rows, old=None):
    ref = {}
    for r in rows:   # best XC8 flash per (program, target), for the ratio column
        if r["compiler"] == "xc8":
            k = (r["program"], r["target"])
            ref[k] = min(ref.get(k, 10**9), int(r["flash"]))
    hdr = f"{'program':10} {'target':6} {'compiler':8} {'flags':8} {'flash':>8} {'unit':5} {'ram':>5} {'x XC8':>6}"
    if old is not None:
        hdr += f" {'d flash':>8} {'d ram':>6}"
    print(hdr)
    for r in rows:
        k = (r["program"], r["target"])
        ratio = f"{int(r['flash']) / ref[k]:.2f}" if k in ref and r["compiler"] == "sdcc" else ""
        line = (f"{r['program']:10} {r['target']:6} {r['compiler']:8} {r['flags']:8} "
                f"{r['flash']:>8} {r['unit']:5} {r['ram']:>5} {ratio:>6}")
        if old is not None:
            o = old.get(key(r))
            if o:
                line += f" {int(r['flash']) - int(o['flash']):>+8} {int(r['ram']) - int(o['ram']):>+6}"
            else:
                line += f" {'new':>8}"
        print(line)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", metavar="FILE")
    ap.add_argument("--compare", metavar="FILE")
    ap.add_argument("--no-xc8", action="store_true")
    args = ap.parse_args()

    rows = measure(not args.no_xc8)
    old = None
    if args.compare:
        with open(args.compare) as f:
            old = {key(r): r for r in csv.DictReader(f, delimiter="\t")}
    print_table(rows, old)

    if args.write:
        with open(args.write, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

    expected = len(glob.glob(os.path.join(SIZE_DIR, "*.c"))) * sum(len(SDCC_FLAGS[t[1]]) for t in TARGETS)
    if sum(r["compiler"] == "sdcc" for r in rows) != expected:
        print("size-bench: some SDCC builds failed (see above)", file=sys.stderr)
        sys.exit(2)
    if old is not None:
        grew = [r for r in rows if r["compiler"] == "sdcc" and key(r) in old and
                (int(r["flash"]) > int(old[key(r)]["flash"]) or int(r["ram"]) > int(old[key(r)]["ram"]))]
        if grew:
            print(f"size-bench: {len(grew)} SDCC row(s) grew against {args.compare}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
