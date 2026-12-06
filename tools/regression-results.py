#!/usr/bin/env python3
"""Per-sub-case results of an SDCC regression run, and the difference between two runs.

  tools/regression-results.py collect RESULTS_DIR > subcases.tsv
      RESULTS_DIR is build/support/regression/results/<port>. One row per sub-case (one
      compiled test program): group, subcase, status, failures, tests, cases.
  tools/regression-results.py compare OLD.tsv NEW.tsv
      Rows whose status or counts differ, plus sub-cases present in only one run.
      Exit 1 if any sub-case got worse (more failures, or pass -> fail/compile/timeout/abnormal).

Status: pass (summary with 0 failures), fail (summary with failures), compile (could not
compile/link), timeout (simulation killed), abnormal (no summary line: crashed or stopped early).
"""

import csv
import os
import re
import sys

FIELDS = ["group", "subcase", "status", "failures", "tests", "cases"]
RANK = {"pass": 0, "fail": 1, "abnormal": 2, "timeout": 2, "compile": 3}


def classify(text):
    if "cannot compile/link" in text:
        return "compile", 1, 1, 1
    if "timeout, simulation killed" in text:
        return "timeout", 1, 1, 1
    m = re.search(r"--- Summary: (\d+)/(\d+)/(\d+):", text)
    if not m:
        return "abnormal", "", "", ""
    f, t, c = (int(x) for x in m.groups())
    return ("fail" if f else "pass"), f, t, c


def collect(results_dir):
    w = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    w.writerow(FIELDS)
    # A test group with iterations has <group>/<subcase>.out files (its top-level <group>.out
    # is just their concatenation); a group without iterations has only <group>.out.
    for entry in sorted(os.listdir(results_dir)):
        if not entry.endswith(".out"):
            continue
        group = entry[:-4]
        gdir = os.path.join(results_dir, group)
        if os.path.isdir(gdir):
            files = [(n[:-4], os.path.join(gdir, n)) for n in sorted(os.listdir(gdir)) if n.endswith(".out")]
        else:
            files = [(group, os.path.join(results_dir, entry))]
        for subcase, path in files:
            with open(path, errors="replace") as f:
                status, fl, t, c = classify(f.read())
            w.writerow([group, subcase, status, fl, t, c])


def load(path):
    with open(path) as f:
        return {(r["group"], r["subcase"]): r for r in csv.DictReader(f, delimiter="\t")}


def compare(old_path, new_path):
    old, new = load(old_path), load(new_path)
    worse = better = changed = 0
    for key in sorted(set(old) | set(new)):
        o, n = old.get(key), new.get(key)
        name = "/".join(key)
        if o is None:
            print(f"only in new   {name}: {n['status']}")
            continue
        if n is None:
            print(f"only in old   {name}: {o['status']}")
            continue
        if (o["status"], o["failures"], o["tests"]) == (n["status"], n["failures"], n["tests"]):
            continue
        changed += 1
        of = int(o["failures"] or 0)
        nf = int(n["failures"] or 0)
        if RANK[n["status"]] > RANK[o["status"]] or (n["status"] == o["status"] and nf > of):
            worse += 1
            tag = "WORSE"
        elif RANK[n["status"]] < RANK[o["status"]] or nf < of:
            better += 1
            tag = "better"
        else:
            tag = "changed"
        print(f"{tag:13} {name}: {o['status']} {o['failures']}/{o['tests']} -> "
              f"{n['status']} {n['failures']}/{n['tests']}")
    print(f"{len(new)} sub-cases; {changed} changed: {worse} worse, {better} better")
    return 1 if worse else 0


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "collect":
        collect(sys.argv[2])
        return 0
    if len(sys.argv) == 4 and sys.argv[1] == "compare":
        return compare(sys.argv[2], sys.argv[3])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
