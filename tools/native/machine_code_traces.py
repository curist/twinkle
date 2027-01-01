#!/usr/bin/env python3
"""The trace of an error that ends a program in machine code, compared line by line with the one on Wasm: all programs and cases of
trace_check.py, which does the same for programs through C.

    tools/native/machine_code_traces.py [--mistakes]

`--mistakes` puts mistakes into the code generator, which traces/in_place.tw, callers.tw and unbound.tw have to notice: functions that went in place of calls are in the trace like all
others. The suite machine_code_traces has the mistakes in the tables. Only on macOS with arm64.
"""
import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import NOT_RUN, jobs, no_machine_code
from machine_code_check import changed_compiler
from machine_code_programs import build_tools
from trace_check import CASES, OPTIONS, TWK, Check, DoesNotCompile, attempt

# In the order of Wasm, and with a stack for overflows that is as large as in all programs.
BUILD = 'machine code'
OPTIONS[BUILD] = []
INLINE = 'compiler/codegen/native/inline.tw'
SITES = 'compiler/codegen/native/sites.tw'
ENCODE = 'compiler/codegen/native/arm64/encode.tw'
MAKE_SSA = 'compiler/codegen/native/make_ssa.tw'
MISTAKES = [
    ('nobody knows who called a function in a function that is in place', (SITES, 's.call.behind(first)', 'call')),
    ('a function in place is still there when it has called another one at its end',
     (INLINE, 'op: .Call(callee, args), span: s.span }', 'op: .Call(callee, args), span: b.span }')),
    ('a function that is in place of the last call comes back', (INLINE, 'w.sites_for(body, call, false)', 'w.sites_for(body, call, true)')),
    ('a question that is written again at the end of a loop has no place',
     (ENCODE, 'b.code.concat(start.code)', 'b.code.concat(start.code.map(fn(i) { (i._0, nowhere) }))')),
    ('a variable that has no value yet is not noticed', (MAKE_SSA, '.Ok(references.trap_if_null(b, b.peek(0)))', '.Ok(b)')),
    ('a function in place counts as its caller', (INLINE, 'in_source := f.sites.len() > 0', 'in_source := false')),
]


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
    missed = 0
    check = MachineCode(folder, [BUILD], pool)
    for name, change in MISTAKES:
        with tempfile.TemporaryDirectory() as copy:
            changed_compiler(copy, [change])
            check.make = [TWK, 'run', f'{copy}/boot/tests/make_whole_program.tw', '--']
            noticed = [p.split('\n')[0] for program in ('in_place.tw', 'callers.tw', 'unbound.tw') for p in attempt(check.compared, program, BUILD)]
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
