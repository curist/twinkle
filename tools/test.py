#!/usr/bin/env python3
"""Run Twinkle's tests.

    make test                 # the default tests
    make test TEST=boot       # compiler tests on Wasm
    make test TEST=without-boot  # the rest of the default checks
    make test TEST="lint npm" # some parts
    make test TEST=list       # show the parts
    make test TEST=all        # every part

Part options come from the environment: NAME (mistakes), FUZZ_FLAGS,
LIBRARY_CHECK_FLAGS and NATIVE_TEST_FLAGS. TEST_NO_BUILD=1 uses the artifacts
that are already in target/ instead of asking make for them.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TWK = "target/twk"

DEFAULT_PARTS = ("lint", "boot", "npm", "docs", "seed", "mistakes-test")
WITHOUT_BOOT = tuple(p for p in DEFAULT_PARTS if p != "boot")
EXTRA_PARTS = ("mistakes", "native", "fuzz", "library", "playground")
ALL_PARTS = DEFAULT_PARTS + EXTRA_PARTS

# What each part builds first. `make` checks whether each is already up to date.
REQUIRES = {
    "lint": ("target/twk",),
    "boot": ("target/boot.wasm", "target/renderer.wasm"),
    "npm": (os.environ.get("STAGE2_WASM") or "target/boot.wasm",),
    "docs": ("target/twk",),
    "seed": (),
    "mistakes-test": ("target/boot.wasm", "target/renderer.wasm"),
    "mistakes": ("target/boot.wasm", "target/renderer.wasm"),
    "native": ("target/twk", "target/boot.wasm"),
    "fuzz": ("target/boot.wasm", "target/renderer.wasm"),
    "library": ("target/boot.wasm", "target/renderer.wasm"),
    "playground": (),
}


def run(cmd, cwd=ROOT):
    try:
        return subprocess.run(cmd, cwd=cwd).returncode
    except FileNotFoundError:
        print(f"error: {cmd[0]} is not installed", file=sys.stderr)
        return 127


def run_all(commands):
    for cmd in commands:
        code = run(cmd)
        if code != 0:
            return code
    return 0


def flag_words(name, default=""):
    return shlex.split(os.environ.get(name) or default)


def part_commands(part):
    if part == "lint":
        return [[TWK, "lint"]]
    if part == "boot":
        return [["tools/build/twk_for_suites.sh", "test"]]
    if part == "npm":
        seed = Path(os.environ.get("STAGE2_WASM") or "target/boot.wasm")
        if not seed.is_absolute():
            seed = ROOT / seed
        shutil.copyfile(seed, ROOT / "src/runtime/js/boot.wasm")
        tests = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tools/checks/js").glob("*.test.mjs"))
        return [["node", "--test", *tests]]
    if part == "docs":
        return [
            ["python3", "tools/checks/doc_examples.py"],
            ["python3", "tools/checks/api_names.py"],
        ]
    if part == "seed":
        return [["python3", "tools/checks/seed_test.py"]]
    if part == "mistakes-test":
        return [["python3", "tools/mistakes/compiler_mistakes_test.py"]]
    if part == "fuzz":
        return [
            ["python3", "tools/fuzz/programs/run.py", *flag_words("FUZZ_FLAGS", "--seconds 60")],
            ["python3", "tools/fuzz/programs/run.py", "--formatted", "--seconds", "20"],
        ]
    if part == "library":
        return [["python3", "tools/checks/library/run.py",
                 *flag_words("LIBRARY_CHECK_FLAGS", "--cases 15 --seed 1")]]
    if part == "native":
        return [["python3", "tools/checks/native/run_all.py", *flag_words("NATIVE_TEST_FLAGS")]]
    if part == "playground":
        return []
    raise ValueError(part)


def run_part(part):
    requirements = REQUIRES[part]
    if requirements and not os.environ.get('TEST_NO_BUILD'):
        code = run(["make", "--no-print-directory", *requirements])
        if code != 0:
            return code

    if part == "mistakes":
        failed = 0
        for name in flag_words("NAME", "inlining native_codegen native_known_values"):
            code = run(["python3", f"tools/mistakes/{name}_mistakes.py"])
            if code != 0:
                failed = code
        return failed

    if part == "playground":
        tests = sorted(str(p.relative_to(ROOT / "playground"))
                       for p in (ROOT / "playground/test").glob("*.test.mjs"))
        return run(["node", "--test", *tests], cwd=ROOT / "playground")
    return run_all(part_commands(part))


def main():
    args = sys.argv[1:]
    if args == ["list"] or args == ["--list"]:
        print("default: " + " ".join(DEFAULT_PARTS))
        print("without-boot: " + " ".join(WITHOUT_BOOT))
        print("all:     " + " ".join(ALL_PARTS))
        return 0

    parts = []
    for arg in args:
        if arg == "all":
            parts.extend(ALL_PARTS)
        elif arg == "without-boot":
            parts.extend(WITHOUT_BOOT)
        else:
            parts.append(arg)
    if not parts:
        parts = list(DEFAULT_PARTS)

    unknown = [p for p in parts if p not in ALL_PARTS]
    if unknown:
        print(f"unknown test part: {', '.join(unknown)} (use TEST=list)", file=sys.stderr)
        return 2

    for part in parts:
        print(f"\n==> test {part}", flush=True)
        code = run_part(part)
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
