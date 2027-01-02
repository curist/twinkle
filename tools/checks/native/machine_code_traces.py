#!/usr/bin/env python3
"""The trace of an error that ends a program in machine code, compared line by line with the one on Wasm: all programs and cases of
trace_check.py, which does the same for programs through C.

    tools/checks/native/machine_code_traces.py [--mistakes]

`--mistakes` puts mistakes into the code generator, which traces/in_place.tw, callers.tw and unbound.tw have to notice: functions that went in place of calls are in the trace like all
others. The suite machine_code_traces has the mistakes in the tables. Only on macOS with arm64.
"""
import argparse
import filecmp
import os
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, NOT_RUN, jobs, no_machine_code
from machine_code_programs import build_tools
from trace_check import CASES, OPTIONS, TRACES, TWK, Check, DoesNotCompile, attempt

sys.path.insert(0, f'{HERE}/machine_code')
from mistakes import IN_TRACES, of_whole_programs, says_no_to_others  # noqa: E402

# In the order of Wasm, and with a stack for overflows that is as large as in all programs.
BUILD = 'machine code'
OPTIONS[BUILD] = []
MAKE = 'tests/make_whole_program.tw'
# Those that show the mistakes.
PROGRAMS = ['in_place.tw', 'callers.tw', 'unbound.tw']


class MachineCode(Check):
    make = None

    def native(self, source, name, options, *_, **__):
        """A script in place of a program."""
        base = f'{self.folder}/{os.path.relpath(source, "/").replace("/", "_")}'
        p = subprocess.run([*(self.make or [f'{self.folder}/make']), source, base], capture_output=True, text=True)
        if p.returncode:
            raise DoesNotCompile(f'{source} has no machine code\n{p.stderr[:3000]}')
        with open(base, 'w') as f:
            f.write(f'#!/bin/sh\nexec {shlex.join([f"{self.folder}/start", f"{base}.image", source])} "$@"\n')
        os.chmod(base, 0o755)
        return base


def missed(folder, pool):
    """The mistakes that no trace shows."""
    check = MachineCode(folder, [BUILD], pool)
    compilers, mistakes = of_whole_programs(folder, IN_TRACES)
    missed = 0
    # The copies have to be right without a mistake.
    for name in PROGRAMS:
        source = f'{TRACES}/{name}'
        for make in [f'{folder}/make'], *compilers.without(MAKE):
            subprocess.run([*make, source, f'{folder}/{make[-1].replace("/", "_")}'], check=True)
        right, *others = [f'{folder}/{make[-1].replace("/", "_")}.image' for make in ([f'{folder}/make'], *compilers.without(MAKE))]
        missed += sum(not filecmp.cmp(right, other, shallow=False) for other in others)
    print(f'{"MISSED" if missed else "ok    "} without a mistake the code is that of the real compiler', flush=True)
    for name, number in mistakes:
        check.make = compilers.command(MAKE, number)
        noticed = [p.split('\n')[0] for program in PROGRAMS for p in attempt(check.compared, program, BUILD)]
        missed += not noticed
        print(f'{"ok    " if noticed else "MISSED"} {name}: {len(noticed)} traces{", like " + noticed[0] if noticed else ""}', flush=True)
    return missed


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--mistakes', action='store_true')
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        build_tools(TWK, folder)
        if args.mistakes:
            return 1 if missed(folder, pool) else 0
        check = MachineCode(folder, [BUILD], pool)
        work = [(check.compared, program, BUILD) for program in CASES]
        work += [(check.without_source, BUILD), (check.without_memory, BUILD), (check.overflow_of_two, BUILD)]
        problems = [p for found in pool.map(lambda w: attempt(*w), work) for p in found]
    for problem in problems:
        print(problem)
    print(f'traces of machine code: {len(problems)} problems')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
