#!/usr/bin/env python3
"""Mistakes in how C checks additions, subtractions and multiplications of `Int` (twinkle.h), which boot/tests/fixtures/language/int_overflow.tw has to notice.
That it passes without one is for check.py.

    tools/native/int_overflow_check.py [NAME ...]

About a minute of processor time.
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import ROOT, builder, copy_of_runtime, jobs, natively, outcome

SOURCE = f'{ROOT}/boot/tests/fixtures/language/int_overflow.tw'
# Name, what to change in twinkle.h, and what it becomes.
MISTAKES = [
    ('no mistake', '', ''),
    ('sums and differences wrap', r'if \(TW_UNLIKELY\(__builtin_##op##_overflow\(\(int64_t\)\(a\), b_, &result_\)\)\)',
     'if (__builtin_##op##_overflow((int64_t)(a), b_, &result_), 0)'),
    ('products wrap', r'if \(TW_UNLIKELY\(__builtin_mul_overflow\(a_, b_, &result_\)\)\)', 'if (__builtin_mul_overflow(a_, b_, &result_), 0)'),
    ('a difference is checked like a sum', r'TW_SUM64_CHECKED\(sub, a, b, stop\)',
     '({ int64_t l_ = (a), r_ = (b); (void)TW_SUM64_CHECKED(add, l_, r_, stop); TW_SUB64(l_, r_); })'),
    ('the function that stops gets another number', r'stop\(result_, b_\);', 'stop(b_, b_);'),
    ('the operands of a product are swapped', r'stop\(a_, b_\);', 'stop(b_, a_);'),
    ('a product is checked without signs', r'__builtin_mul_overflow\(a_, b_, &result_\)', '__builtin_mul_overflow((uint64_t)a_, (uint64_t)b_, (uint64_t *)&result_)'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    chosen = [m for m in MISTAKES if m is MISTAKES[0] or not args.names or any(n in m[0] for n in args.names)]
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([builder(args.twk), 'build', SOURCE, '--c-files', f'{folder}/c'], check=True, stdout=subprocess.DEVNULL)

        def problem(mistake):
            name, pattern, replacement = mistake
            runtime = f'{folder}/{name.replace(" ", "_")}'
            reason = copy_of_runtime(runtime, *(['twinkle.h', pattern, replacement] if pattern else []))
            if reason:
                return reason
            built = subprocess.run([f'{runtime}/build.sh', f'{folder}/c', '-o', f'{runtime}/program', '-O1'], capture_output=True, text=True)
            if built.returncode:
                return f'clang fails\n{built.stderr[:3000]}'
            printed, error, code = outcome(natively([f'{runtime}/program']))
            # The program says with this exit code which result is wrong.
            if (printed, code) != ((b'', 3) if pattern else (b'ok\n', 0)):
                return f'{"nobody noticed" if pattern else "it fails"}: {printed} {error} (exit code {code})'

        failed = 0
        with ThreadPoolExecutor(jobs(4)) as pool:
            for (name, *_), wrong in zip(chosen, pool.map(problem, chosen)):
                failed += bool(wrong)
                print(f'{"FAILED" if wrong else "ok":7}{name}' + (f': {wrong}' if wrong else ''), flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
