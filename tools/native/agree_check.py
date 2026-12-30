#!/usr/bin/env python3
"""What the compiler and the runtime in C have to agree on is written in one place. So a change there needs none in the
other one, or clang refuses it. Each test makes such a change.

    tools/native/agree_check.py

About 20 s of processor time.
"""
import argparse
import os
import subprocess
import sys
import tempfile

from check import BUILDS, HERE, ROOT, builder, copy_of_runtime, natively, often, outcome


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    failed = 0

    def report(name, problem=''):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f': {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder:
        source = f'{HERE}/programs/task_errors.tw'
        subprocess.run([builder(args.twk), 'build', source, '--c-files', f'{folder}/c'], check=True, stdout=subprocess.DEVNULL)

        def with_runtime(name, *change):
            """The program with a runtime that has this change, and what clang says."""
            problem = copy_of_runtime(f'{folder}/{name}', *change)
            if problem:
                raise RuntimeError(f'{name}: {problem}')
            built = subprocess.run([f'{folder}/{name}/build.sh', f'{folder}/c', '-o', f'{folder}/{name}/program', *BUILDS['types']],
                                   capture_output=True, text=True, env={**os.environ, 'NO_COLOR': '1'})
            return f'{folder}/{name}/program', built.returncode, built.stderr

        # ── Types ──
        # New ones before and behind the others give all of them other ids and other places in the table.
        want = outcome([args.twk, 'run', source])
        program, code, said = with_runtime(
            'types', 'twinkle.h', r'(#define TW_TYPES_OF_RUNTIME\(RECORD, ARRAY\) *\\\n)((?:.*\\\n)*)(.*\n)',
            r'struct tw_new_record { uint64_t header; double n; tw_ref a; void *p; tw_ref b, c; };\n'
            r'struct tw_new_array { uint64_t header; double at[]; };\n'
            r'\1 RECORD(TW_NEW_1, tw_new_record, TW_REFERENCE(tw_new_record, a) TW_REFERENCE(tw_new_record, c)) \\\n'
            r'\2 ARRAY(TW_NEW_2, tw_new_array) \\\n\3')
        if code:
            report('new types of the runtime', said[:2000])
        else:
            for mode, environment in {'': {}, ' with collections': often(1)}.items():
                got = outcome(natively([program]), environment)
                report(f'new types of the runtime{mode}', '' if got == want else f'{got}, wanted {want}')

        # ── The collector ──
        # The compiler has it as Twinkle, and the runtime calls it.
        _, _, said = with_runtime('collector', 'twinkle.h', r'(tw_collector_create\(int64_t addresses, )', r'\1int64_t more, ')
        report('a function of the collector with other parameters',
               '' if "conflicting types for 'tw_collector_create'" in said else f'clang says {said[:2000]!r}')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
