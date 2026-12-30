#!/usr/bin/env python3
"""Make mistakes in what connects programs with the collector, one at a time, and see that a run with
collections at every allocation notices each of them (see tools/native/twinkle_heap.c). Without this,
nobody knows whether check.py would find anything.

    tools/native/connection_check.py [--builds O0,O2]

The programs without a mistake have to pass in the same runs. Prints for each mistake
the runs that notice it. `often` only collects often, and prints something else or crashes. `fill` also writes over memory that was freed, and `check` checks all objects.
"""
import argparse
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, ROOT, RUNTIME, every, jobs, natively, outcome

# Some mistakes let a program run forever, without any allocation that could be counted. The limit is for
# the time of the processor, so it does not depend on what else the machine does.
# Programs without a mistake need at most a third of it.
CPU_SECONDS = 20
MODES = {
    'often': {},
    'fill': {'TW_GC_FILL': '1'},
    'check': {'TW_GC_CHECK': '1'},
}

# A name, the program that shows it, the file (`c` for the C of the program), and a pattern with what
# comes in its place. It has to be there exactly once. Without optimization nothing stays in registers
# only, and clang leaves copies of references everywhere, so `O2` is for mistakes that cannot show there.
# On x86-64 the few registers that a function has to leave as they were are all written to the stack by the
# collector's own functions, because these need them. system_check.py looks at the registers directly.
MISTAKES = [
    ('registers are not searched', 'registers', 'twinkle_heap.c',
     r'\n  add_registers_and_stack\(\);', r'\n  add_stack();', 'O2', 'aarch64'),
    ('the stack is not searched', 'registers', 'twinkle_heap.c',
     r'\n  add_registers_and_stack\(\);', ''),
    ('the stack is searched from the wrong end', 'collections', 'twinkle_heap.c',
     r'\(int64_t\)here, \(int64_t\)tw_stack_end', '(int64_t)here - (tw_stack_end - here), (int64_t)here'),
    ('the search ends too early in the stack', 'registers', 'twinkle.c',
     r'(\n  )(program\(\);)', r'\1tw_stack_end = (char *)__builtin_frame_address(0) - 400;\1\2', 'O2'),
    ('a global is left out', 'collections', 'c',
     r'(tw_globals\[\] = \{\n)  &\w+,', r'\1'),
    ('a global of the program is left out', 'globals', 'c',
     r'(tw_globals\[\] = \{[^}]*?)  &user__global_local_0,', r'\1'),
    ('an offset in the table of types is wrong', 'collections', 'c',
     r'offsetof\(struct rt_types__PVec, f_tail\)', 'offsetof(struct rt_types__PVec, f_root)'),
    ('an offset leads to a number', 'collections', 'c',
     r'offsetof\(struct rt_types__String, f_bytes\)', 'offsetof(struct rt_types__String, f_len)'),
    ('a type has one reference too few', 'collections', 'c',
     r'(sizeof\(struct rt_types__PVec\), 0, )2', r'\g<1>1'),
    ('arrays have no references', 'collections', 'c',
     r'(sizeof\(\(\(struct rt_types__Array \*\)0\)->at\[0\]\), )1', r'\g<1>0'),
    ('the size of a type is wrong', 'collections', 'c',
     r'sizeof\(struct rt_types__String\), 0,', 'sizeof(struct rt_types__String) - 8, 0,'),
    ('a new array is not cleared by a host function', 'host_objects', 'twinkle_host.h',
     r'return TW_ARRAY_ZERO\(rt_types__Array, length\)', 'return TW_NEW_ARRAY(rt_types__Array, length)'),
    ('a new array is not cleared by the program', 'collections', 'twinkle.h',
     r'\n    memset\(\(\(struct T \*\)a_\)->at, 0, [^;]*;', '\n    (void)0;'),
    ('a string is made before its bytes', 'host_objects', 'twinkle_host.h',
     r'(tw_ref bytes = tw_new_bytes\(text, length\);)\n  (tw_ref r = TW_NEW\(rt_types__String\);)', r'\2\n  \1'),
    ('the last field comes too late', 'host_objects', 'twinkle_host.h',
     r'\n  (tw_ref payload = tw_new_array\(1\);\n  tw_put\(payload, 0, value\);)\n  (tw_ref r = TW_NEW\(rt_types__Variant\);)',
     r'\n  \2\n  \1'),
    ('the last elements of an array are not counted', 'collections', 'twinkle.h',
     r'\(uint32_t\)\(n\) \* sizeof\(\(\(struct T \*\)0\)->at\[0\]\) \+ 7\)', '(uint32_t)(n) * sizeof(((struct T *)0)->at[0]))'),
    ('a reference is hidden', 'host_objects', 'twinkle_host.h',
     r'(static tw_ref tw_new_result\(int32_t variant, tw_ref value\) \{\n)(  tw_ref payload = tw_new_array\(1\);\n)',
     r'\1  uintptr_t hidden = ~(uintptr_t)value;\n  __asm__ volatile("" : "+r"(hidden));\n  value = 0;\n'
     r'\2  value = (tw_ref)~hidden;\n', 'O2'),
]


NO_MISTAKE = 'no mistake'
PROCESSOR = os.environ.get('NATIVE_TARGET', platform.machine()).split('-')[0].replace('arm64', 'aarch64')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default='O0,O2')
    p.add_argument('--jobs', type=int, default=jobs(6))
    args = p.parse_args()

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        programs = {}
        for program in sorted({m[1] for m in MISTAKES}):
            path = f'{HERE}/programs/{program}.tw'
            subprocess.run([args.twk, 'build', path, '-o', f'{folder}/{program}.c'], check=True, stdout=subprocess.DEVNULL)
            programs[program] = (open(f'{folder}/{program}.c').read(), outcome([args.twk, 'run', path]), every(path))

        def noticed(mistake, number, build):
            """The runs that notice the mistake with their messages, or a reason why there are none."""
            name, program, file, pattern, replacement, *_ = mistake
            c, want, n = programs[program]
            here = f'{folder}/{number}_{build}'
            os.makedirs(here)
            for f in RUNTIME:
                shutil.copy(f'{HERE}/{f}', here)
            with open(f'{here}/program.c', 'w') as f:
                f.write(c)
            path = f'{here}/{"program.c" if file == "c" else file}'
            if name != NO_MISTAKE:
                text, count = re.subn(pattern, replacement, open(path).read())
                if count != 1:
                    return {}, f'the text to change is there {count} times'
                with open(path, 'w') as f:
                    f.write(text)
            built = subprocess.run([f'{here}/build.sh', f'{here}/program.c', '-o', f'{here}/program', *BUILDS[build]],
                                   capture_output=True, text=True)
            if built.returncode:
                return {}, built.stderr[:1000]

            def run(mode):
                # The check ends the program at the first mistake, so it has time for every allocation.
                # Some mistakes last only until the next one.
                often = 1 if mode == 'check' and name != NO_MISTAKE else n
                return outcome(natively([f'{here}/program']), {'TW_GC_EVERY': str(often), **MODES[mode]}, CPU_SECONDS)

            with ThreadPoolExecutor(len(MODES)) as modes:
                outcomes = dict(zip(MODES, modes.map(run, MODES)))
            # A run that takes too long says nothing about a mistake.
            return {mode: got[1] or ('other output' if got[2] == 0 else f'exit code {got[2]}')
                    for mode, got in outcomes.items()
                    if got != want and (got[2] != -signal.SIGXCPU or name == NO_MISTAKE)}, 'nobody notices it'

        failed = 0
        runs = [(m, i, build) for build in args.builds.split(',') for i, m in enumerate(MISTAKES)
                if (len(m) == 5 or m[5] == build) and (len(m) < 7 or m[6] == PROCESSOR)]
        runs += [((NO_MISTAKE, program, 'c', '', ''), program, build) for build in args.builds.split(',') for program in programs]
        for (mistake, _, build), (found, reason) in zip(runs, pool.map(lambda r: noticed(*r), runs)):
            if mistake[0] == NO_MISTAKE:
                fine, note = not found, f' in {mistake[1]}'
            else:
                fine, note = bool(found), '' if found else f': {reason}'
            failed += not fine
            print(f'{"ok" if fine else "FAILED":7}{build} {mistake[0]}{note}')
            for mode, message in found.items():
                print(f'         {mode:6} {message}', flush=True)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
