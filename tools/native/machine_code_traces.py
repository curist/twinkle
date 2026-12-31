#!/usr/bin/env python3
"""The trace of an error that ends a program in machine code, compared line by line with the one on Wasm: all programs and cases of
trace_check.py, which does the same for programs through C.

    tools/native/machine_code_traces.py

The suite machine_code_traces has the mistakes in the tables. Only on macOS with arm64.
"""
import os
import platform
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import jobs
from machine_code_programs import build_tools
from trace_check import CASES, OPTIONS, TWK, Check, DoesNotCompile, attempt

# In the order of Wasm, and with a stack for overflows that is as large as in all programs.
BUILD = 'machine code'
OPTIONS[BUILD] = []


class MachineCode(Check):
    def native(self, source, name, options, *_, **__):
        """A script in place of a program."""
        base = f'{self.folder}/{os.path.relpath(source, "/").replace("/", "_")}'
        p = subprocess.run([f'{self.folder}/make', source, base], capture_output=True, text=True)
        if p.returncode:
            raise DoesNotCompile(f'{source} has no machine code\n{p.stderr[:3000]}')
        with open(base, 'w') as f:
            f.write(f'#!/bin/sh\nexec {shlex.join([f"{self.folder}/loader", "run", f"{base}.code", f"{base}.plan"])} "$@"\n')
        os.chmod(base, 0o755)
        return base


def main():
    if (platform.system(), platform.machine()) != ('Darwin', 'arm64'):
        print('nothing to do: machine code is only made for macOS on arm64 so far')
        return 0
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        build_tools(TWK, folder)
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
