#!/usr/bin/env python3
"""Run Twinkle's benchmarks.

    make bench                          # the vector benchmarks
    make bench BENCH=concat_prepend     # one vector benchmark
    make bench BENCH="guard compare"    # some suites
    make bench BENCH=list               # show the parts
    make bench BENCH=all                # every suite

Suites are vector, guard, compare and awfy; BENCH may also name a file in
examples/performance/compiler/ without its .tw extension.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TWK = "target/twk"
VECTOR_DIR = ROOT / "examples/performance/compiler"
SUITES = ("vector", "guard", "compare", "awfy")
VECTOR_NAMES = tuple(p.stem for p in sorted(VECTOR_DIR.glob("*.tw")))


def run(cmd, cwd=ROOT):
    try:
        return subprocess.run(cmd, cwd=cwd).returncode
    except FileNotFoundError:
        print(f"error: {cmd[0]} is not installed", file=sys.stderr)
        return 127


def show_list():
    print("suites: " + " ".join(SUITES))
    print("vector: " + " ".join(VECTOR_NAMES))


def run_vector(files):
    for path in files:
        print(f"\n==> {path.relative_to(ROOT)}", flush=True)
        code = run([TWK, "run", str(path.relative_to(ROOT))])
        if code != 0:
            return code
    return 0


def main():
    args = sys.argv[1:]
    if args == ["list"] or args == ["--list"]:
        show_list()
        return 0

    parts = []
    for arg in args:
        if arg == "all":
            parts.extend(SUITES)
        else:
            parts.append(arg)
    if not parts:
        parts = ["vector"]

    unknown = [p for p in parts if p not in SUITES and p not in VECTOR_NAMES]
    if unknown:
        print(f"unknown bench part: {', '.join(unknown)} (use BENCH=list)", file=sys.stderr)
        return 2

    code = run(["make", "--no-print-directory", TWK])
    if code != 0:
        return code

    for part in parts:
        if part == "vector":
            code = run_vector(sorted(VECTOR_DIR.glob("*.tw")))
        elif part in VECTOR_NAMES:
            code = run_vector([VECTOR_DIR / f"{part}.tw"])
        elif part == "guard":
            print("\n==> bench guard", flush=True)
            code = run(["python3", "tools/bench/check_vector_scaling.py"])
        elif part == "compare":
            print("\n==> bench compare", flush=True)
            code = run(["python3", "tools/bench/bench_persistent_compare.py"])
        elif part == "awfy":
            print("\n==> bench awfy", flush=True)
            code = run(["examples/performance/awfy/run.sh"])
        else:
            code = 2
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
