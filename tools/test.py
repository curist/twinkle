#!/usr/bin/env python3
"""Run Twinkle's tests.

    make test                 # the default tests
    make test TEST=boot       # one part
    make test TEST="lint npm" # some parts
    make test TEST=list       # show the parts
    make test TEST=all        # every part

Part options come from the environment: NAME (mistakes), FUZZ_FLAGS,
LIBRARY_CHECK_FLAGS, NATIVE_TEST_FLAGS and LINUX_FLAGS.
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

DEFAULT_PARTS = ("lint", "rust", "boot", "npm", "docs", "seed", "mistakes-test")
EXTRA_PARTS = ("mistakes", "native", "native-linux", "fuzz", "library", "check-stage0", "playground")
ALL_PARTS = DEFAULT_PARTS + EXTRA_PARTS

# What each part builds first. `make` checks whether each is already up to date.
REQUIRES = {
    "lint": ("target/twk",),
    "rust": (),
    "boot": ("target/boot.wasm", "target/renderer.wasm"),
    "npm": (os.environ.get("STAGE2_WASM") or "target/boot.wasm",),
    "docs": ("target/twk",),
    "seed": (),
    "mistakes-test": ("target/boot.wasm", "target/renderer.wasm"),
    "mistakes": ("target/boot.wasm", "target/renderer.wasm"),
    "native": ("target/twk", "target/boot.wasm"),
    "native-linux": ("target/twk", "target/boot.wasm"),
    "fuzz": ("target/boot.wasm", "target/renderer.wasm"),
    "library": ("target/boot.wasm", "target/renderer.wasm"),
    "check-stage0": (os.environ.get("STAGE2_WASM") or "target/boot.wasm",),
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
    if part == "rust":
        return [["cargo", "test", "--release"]]
    if part == "boot":
        return [["tools/twk_for_suites.sh", "test"]]
    if part == "npm":
        seed = Path(os.environ.get("STAGE2_WASM") or "target/boot.wasm")
        if not seed.is_absolute():
            seed = ROOT / seed
        shutil.copyfile(seed, ROOT / "tools/js_runtime/boot.wasm")
        tests = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tools/js_runtime").glob("*.test.mjs"))
        return [["node", "--test", *tests]]
    if part == "docs":
        return [
            ["python3", "tools/check_doc_examples.py"],
            ["python3", "tools/check_api_names.py"],
        ]
    if part == "seed":
        return [
            ["python3", "tools/seed_test.py"],
            ["python3", "tools/seed_test.py", "--mistakes"],
        ]
    if part == "mistakes-test":
        return [["python3", "tools/compiler_mistakes_test.py"]]
    if part == "fuzz":
        return [
            ["python3", "tools/program_fuzz/run.py", *flag_words("FUZZ_FLAGS", "--seconds 60")],
            ["python3", "tools/program_fuzz/run.py", "--formatted", "--seconds", "20"],
        ]
    if part == "library":
        return [["python3", "tools/library_check/run.py",
                 *flag_words("LIBRARY_CHECK_FLAGS", "--cases 15 --seed 1")]]
    if part == "native":
        return [["python3", "tools/native/run_all.py", *flag_words("NATIVE_TEST_FLAGS")]]
    if part == "native-linux":
        return [["tools/native/linux_check.sh", *flag_words("LINUX_FLAGS")]]
    if part == "check-stage0":
        return []
    if part == "playground":
        return []
    raise ValueError(part)


def run_part(part):
    requirements = REQUIRES[part]
    if requirements:
        code = run(["make", "--no-print-directory", *requirements])
        if code != 0:
            return code

    if part == "mistakes":
        failed = 0
        for name in flag_words("NAME", "inlining native_codegen native_known_values"):
            code = run(["python3", f"tools/{name}_mistakes.py"])
            if code != 0:
                failed = code
        return failed

    if part == "check-stage0":
        code = run(["make", "--no-print-directory", "boot-from-stage0"])
        if code != 0:
            return code
        seed = Path(os.environ.get("STAGE2_WASM") or "target/boot.wasm")
        if not seed.is_absolute():
            seed = ROOT / seed
        from_stage0 = ROOT / "target/from-stage0/boot.wasm"
        if seed.read_bytes() != from_stage0.read_bytes():
            print("error: the compiler built from the seed is not the one built through stage0",
                  file=sys.stderr)
            return 1
        print("The seed and stage0 lead to the same compiler.")
        return 0

    if part == "playground":
        tests = sorted(str(p.relative_to(ROOT / "playground"))
                       for p in (ROOT / "playground/test").glob("*.test.mjs"))
        return run(["node", "--test", *tests], cwd=ROOT / "playground")
    return run_all(part_commands(part))


def main():
    args = sys.argv[1:]
    if args == ["list"] or args == ["--list"]:
        print("default: " + " ".join(DEFAULT_PARTS))
        print("all:     " + " ".join(ALL_PARTS))
        return 0

    parts = []
    for arg in args:
        if arg == "all":
            parts.extend(ALL_PARTS)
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
