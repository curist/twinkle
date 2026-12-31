#!/usr/bin/env python3
"""Whether other tasks go on while one is in a long call (docs/design/long-calls.md).

  tools/native/long_call_check.py

system/long_calls.c has the cases. It is built so that each call is long at once, with one place and with three. So no test depends on a clock: a call that waits
for another task sees at once if no thread could run that one, and says so. Not a part of run_all.py until calls give up their place: until then the cases with
calls that wait for others fail with `a task is ready, and all threads are in calls`.
"""
import os
import subprocess
import sys
import tempfile

from check import ROOT, limited, natively, not_killed, often
from shared_heap_check import program_for

OPTIONS = ['-O2', '-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS', '-DTW_LONG_CALLS']
PLACES = [1, 3]
CASES = ['pipe', 'as_many', 'calculate', 'many', 'collects']


def main():
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        program = program_for(os.environ.get('TWK', f'{ROOT}/target/twk'), folder, 'long_calls.c')
        for places in PLACES:
            exe, problem = program(f'with_{places}', [*OPTIONS, f'-DTW_THREADS={places}'])
            if problem:
                sys.exit(problem)
            for case in CASES:
                command = natively([exe, case])
                got = subprocess.run(limited(command, 60), capture_output=True, text=True, errors='replace', timeout=600,
                                     env={'TW_HEAP_MB': '200', **os.environ, 'NO_COLOR': '1', **(often(1) if case == 'collects' else {})})
                not_killed(got.returncode, command)
                good = (got.stdout, got.stderr, got.returncode) == ('ok\n', '', 0)
                failed += not good
                print(f'{"ok" if good else "FAILED":7}{places} places, {case}' + ('' if good else f': {got.returncode} {got.stdout}{got.stderr.strip()[:300]}'), flush=True)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
