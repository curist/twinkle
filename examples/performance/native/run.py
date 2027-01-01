#!/usr/bin/env python3
"""Compare the programs in this directory between two or more ways to run them. See README.md."""

import argparse
import json
import math
import os
import re
import shlex
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
V8_FLAGS = (ROOT / "tools/deno_v8_flags").read_text().strip()
WASM_RUNNER = ROOT / "tools/js_runtime/run_wasm_file.mjs"
NATIVE_BUILD = "TWK={twk} {root}/tools/native/build.sh {src} -o {out}"

# How to build and to run a program, by the name of the side. In the commands stand {src} for the
# program, {out} for what the build has to write (a file with this name, or with .wasm at the end), {twk}
# for the compiler and {root} for the repository. `--side NAME BUILD RUN` gives others.
SIDES = {
    # The runtime and the V8 of `twk run`, without the time and memory of the compiler.
    "v8": (
        "{twk} build {src} -o {out}.wasm",
        f"deno run -A --v8-flags={V8_FLAGS} {WASM_RUNNER} {{out}}.wasm",
    ),
    "twk": ("true", "{twk} run {src}"),
    # The one place for the C backend.
    "native": (NATIVE_BUILD, "{out}"),
    # Without the collector. All memory that a program needs was used before the start, so that the
    # system takes no time for it.
    "never_free": (f"{NATIVE_BUILD} -DTW_NEVER_FREE", "env TW_TOUCH_MB=5000 {out}"),
    "no_checks": (f"{NATIVE_BUILD} -DTW_NO_CHECKS", "{out}"),
    "malloc": (f"{NATIVE_BUILD} -DTW_ALLOC_MALLOC", "{out}"),
}

PROGRAMS = [
    "vector_updates",
    "dict_updates_int",
    "dict_updates_string",
    "records",
    "number_loops",
    "sorting",
    "dicts",
    "parser",
    "tail_calls",
    "calls",
    "strings",
    "string_search",
    "awfy",
]


class Side:
    def __init__(self, name, build, run, directory, twk):
        self.name = name
        self.build_command = build
        self.run_command = run
        self.directory = directory / name
        self.directory.mkdir(parents=True, exist_ok=True)
        self.twk = twk

    def fill(self, command, program, quote=str):
        values = {
            "src": HERE / f"{program}.tw",
            "out": self.directory / program,
            "twk": self.twk,
            "root": ROOT,
        }
        for name, value in values.items():
            command = command.replace("{" + name + "}", quote(str(value)))
        return command

    def build(self, program):
        """Build a program. Gives the seconds, and an error or None."""
        start = time.perf_counter()
        done = subprocess.run(
            self.fill(self.build_command, program, shlex.quote),
            shell=True, cwd=ROOT, capture_output=True, text=True,
        )
        seconds = time.perf_counter() - start
        if done.returncode != 0:
            return seconds, f"exit code {done.returncode}: {(done.stderr or done.stdout).strip()[:2000]}"
        return seconds, None

    def size(self, program):
        out = self.directory / program
        for file in (out, out.with_suffix(".wasm")):
            if file.is_file():
                return file.stat().st_size
        return None

    def command(self, program):
        return [self.fill(word, program) for word in shlex.split(self.run_command)]

    def run(self, program):
        """Run a program. Gives its cases by name, its memory in bytes, and an error or None."""
        done = subprocess.run(
            ["/usr/bin/time", "-l", *self.command(program)], cwd=ROOT, capture_output=True, text=True
        )
        if done.returncode != 0:
            return {}, None, f"exit code {done.returncode}: {done.stderr.strip()[:500]}"
        memory = re.search(r"(\d+)\s+peak memory footprint", done.stderr)
        return parse_cases(done.stdout), int(memory.group(1)) if memory else None, None

    def start_up(self):
        start = time.perf_counter()
        subprocess.run(self.command("empty"), cwd=ROOT, stdout=subprocess.DEVNULL)
        return (time.perf_counter() - start) * 1000


def parse_cases(output):
    cases = {}
    for line in output.splitlines():
        if line.startswith("bench\t"):
            _, name, _, _, median, q1, q3, low, mean, late_early, checksum = line.split("\t")
            cases[name] = {
                "median": float(median), "q1": float(q1), "q3": float(q3), "min": float(low), "mean": float(mean),
                "late_early": float(late_early), "checksum": checksum,
            }
    return cases


def spread(values):
    """Half the distance from the lowest to the highest value, as a part of the median."""
    return (max(values) - min(values)) / 2 / statistics.median(values)


def short(ns):
    for unit, limit in (("ns", 1e3), ("us", 1e6), ("ms", 1e9)):
        if ns < limit:
            return f"{ns / (limit / 1e3):.3g} {unit}" if ns < limit * 0.9995 else f"{ns / limit:.3g}"
    return f"{ns / 1e9:.3g} s"


def table(rows):
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        cells = [row[0].ljust(widths[0])] + [c.rjust(w) for c, w in zip(row[1:], widths[1:])]
        print("  ".join(cells).rstrip())


def load():
    return " ".join(f"{x:.1f}" for x in os.getloadavg())


def compare_times(program, sides, runs, column):
    """Print the cases of one program. Gives the ratios to the first side, by the other sides."""
    base = sides[0]
    header = [program]
    for side in sides:
        header += [side.name, "+-"]
    for side in sides[1:]:
        header += [f"{side.name}/{base.name}", "lowest..highest"]
    rows, ratios = [header], {side.name: [] for side in sides[1:]}
    problems = []
    names = [name for name in runs[base.name][0] if all(name in r for s in sides for r in runs[s.name])]
    for name in names:
        found = {side.name: [run[name] for run in runs[side.name]] for side in sides}
        checksums = {side: {case["checksum"] for case in cases} for side, cases in found.items()}
        if len(set.union(*checksums.values())) != 1:
            problems.append(f"{program}/{name}: checksums differ: {checksums}")
        for side, cases in found.items():
            change = statistics.median(case["late_early"] for case in cases)
            if abs(change - 1) > 0.2:
                problems.append(
                    f"{program}/{name}: on {side} the later rounds take {change:.2f} times as long as the earlier ones"
                )
        medians = {side: [case[column] for case in cases] for side, cases in found.items()}
        row = [f"  {name}"]
        for side in sides:
            row += [short(statistics.median(medians[side.name])), f"{spread(medians[side.name]):.1%}"]
        for side in sides[1:]:
            pairs = [a / b for a, b in zip(medians[side.name], medians[base.name])]
            ratios[side.name].append(statistics.median(pairs))
            row += [f"{statistics.median(pairs):.3f}", f"{min(pairs):.3f}..{max(pairs):.3f}"]
        rows.append(row)
    if len(rows) > 1:
        table(rows)
    for side in sides:
        missing = {name for s in sides for r in runs[s.name] for name in r} - set(names)
        if missing and side is base:
            problems.append(f"{program}: not on every side: {', '.join(sorted(missing))}")
    return ratios, problems


def geometric_mean(values):
    return math.exp(statistics.fmean(math.log(v) for v in values))


def measure(sides, programs, count, column):
    problems, all_ratios, details, record = [], {side.name: [] for side in sides[1:]}, [], {}
    usable = []
    for program in ["empty", *programs]:
        row = [f"  {program}"]
        for side in sides:
            seconds, error = side.build(program)
            if error:
                problems.append(f"{program}: {side.name} does not build: {error}")
                break
            size = side.size(program)
            row += [f"{seconds:.2f} s", f"{size / 1024:.0f} KB" if size else "-"]
        else:
            usable.append(program)
            details.append(row)

    print(f"{column} time of a round, for one operation, {count} runs. Load before: {load()}")
    for program in usable:
        if program == "empty":
            continue
        runs = {side.name: [] for side in sides}
        memory = {side.name: [] for side in sides}
        error = None
        for i in range(count):
            # The other way around each time, so that no side always comes first.
            for side in sides if i % 2 == 0 else reversed(sides):
                cases, peak, error = side.run(program)
                if error:
                    problems.append(f"{program}: {side.name} fails: {error}")
                    break
                runs[side.name].append(cases)
                memory[side.name].append(peak or 0)
            if error:
                break
        if error:
            continue
        print()
        ratios, found = compare_times(program, sides, runs, column)
        problems += found
        for name, values in ratios.items():
            all_ratios[name] += values
            if values:
                print(f"  {name}: geometric mean {geometric_mean(values):.3f}, highest {max(values):.3f}")
        peaks = [f"{name} {statistics.median(peak) / 2**20:.0f} MB" for name, peak in memory.items()]
        print(f"  peak memory: {', '.join(peaks)}")
        sys.stdout.flush()
        record[program] = {"cases": runs, "memory": memory}

    print()
    for name, values in all_ratios.items():
        if values:
            print(f"all cases, {name}/{sides[0].name}: geometric mean {geometric_mean(values):.3f}, "
                  f"lowest {min(values):.3f}, highest {max(values):.3f}")
    if "empty" in usable and not any(side.run("empty")[2] for side in sides):
        starts = {side.name: [] for side in sides}
        for i in range(max(10, count)):
            for side in sides if i % 2 == 0 else reversed(sides):
                starts[side.name].append(side.start_up())
        record["start_up_ms"] = starts
        print("start-up of an empty program: " + ", ".join(
            f"{name} {statistics.median(ms):.1f} ms +-{spread(ms):.0%}" for name, ms in starts.items()))
    elif "empty" in usable:
        problems.append("empty: does not run on every side")
    print(f"load after: {load()}")
    print()
    table([["build time and size"] + [t for side in sides for t in (side.name, "")]] + details)
    if problems:
        print("\nPROBLEMS")
        for problem in problems:
            print(f"- {problem}")
    return record, bool(problems)


def allocated(side, program, flags):
    """All bytes that a program allocates on V8, from what the collector reports."""
    command = ["deno", "run", "-A", f"--v8-flags={V8_FLAGS},--trace-gc{flags}",
               str(WASM_RUNNER), str(side.directory / f"{program}.wasm")]
    output = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True).stdout
    total, after = 0.0, 0.0
    for before, left in re.findall(r"ms: [^\n]*? ([\d.]+) \([\d.]+\) -> ([\d.]+) \([\d.]+\) MB", output):
        total += max(0.0, float(before) - after)
        after = float(left)
    return total


def print_allocations(side, programs):
    rows = [["allocated in all", "V8", "V8 without optimizing"]]
    for program in programs:
        _, error = side.build(program)
        if error:
            raise SystemExit(error)
        rows.append([f"  {program}"] + [f"{allocated(side, program, f):.0f} MB" for f in ("", ",--liftoff-only")])
    table(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("programs", nargs="*", metavar="PROGRAM", help=f"some of: {', '.join(PROGRAMS)}")
    parser.add_argument("--side", action="append", nargs="+", metavar=("NAME", "BUILD RUN"),
                        help=f"a side to measure: one of {', '.join(SIDES)}, or a new name with a command to build "
                             "and one to run. NAME=KNOWN measures a known side under another name. "
                             "The others are compared with the first")
    parser.add_argument("--runs", type=int, default=5, help="how often each side runs each program (5)")
    parser.add_argument("--time", choices=("median", "mean", "min"), default="median",
                        help="which time of the rounds of a run is compared (median). Collections of "
                             "garbage are often only seen in the mean")
    parser.add_argument("--twk", default=str(ROOT / "target/twk"), help="the compiler")
    parser.add_argument("--out", type=Path, help="directory for the built programs (a temporary one)")
    parser.add_argument("--json", type=Path, help="write all numbers to this file")
    parser.add_argument("--allocations", action="store_true",
                        help="only print how much each program allocates on V8")
    args = parser.parse_args()

    unknown = set(args.programs) - set(PROGRAMS)
    if unknown:
        parser.error(f"no such program: {', '.join(sorted(unknown))}")
    programs = args.programs or PROGRAMS
    with tempfile.TemporaryDirectory() as temporary:
        directory = (args.out or Path(temporary)).resolve()
        sides = []
        for given in args.side or [["v8"], ["native"]]:
            if len(given) == 1:
                name, _, known = given[0].partition("=")
                if (known or name) in SIDES:
                    given = [name, *SIDES[known or name]]
            if len(given) != 3:
                parser.error("--side takes a known name, or a name and two commands. Programs go before it")
            if given[0] in {side.name for side in sides}:
                parser.error(f"two sides with the name {given[0]}")
            sides.append(Side(*given, directory, Path(args.twk).resolve()))
        if args.allocations:
            print_allocations(Side("v8", *SIDES["v8"], directory, Path(args.twk).resolve()), programs)
            return
        record, failed = measure(sides, programs, args.runs, args.time)
        if args.json:
            args.json.write_text(json.dumps(record, indent=1))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
