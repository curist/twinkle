#!/usr/bin/env python3
"""Child processes can run the code that their parent has loaded, however busy the machine is.

    tools/checks/native/code_after_fork.py

machine_code/children.c brings each parent into the state in which macOS gives a child the wrong rights for the code. Then the same with a loader that does
nothing for children, and with one that does it in the first child only: then rounds have to end with a bus error. How many depends on the machine: if it
is busy, macOS takes the processor from the parent once more before the fork, and then the child gets the right ones. Of several hundred rounds it was
never less than a sixth. Only on macOS with arm64. One minute of processor time.
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile

from check import HERE, NOT_RUN, ROOT, copy_of_runtime, no_machine_code

sys.path.insert(0, f'{HERE}/machine_code')
from loader import build_loader  # noqa: E402

ROUNDS = 300
HEADER = 'twinkle_machine_code.h'
MISTAKES = {
    'a child takes over what the thread could do': (HEADER, r'pthread_atfork\(0, 0, tw_close_code\)', 'pthread_atfork(0, 0, 0)'),
    'only the first child closes the code': (HEADER, r'(static void tw_close_code\(void\) \{) (.*) \}\n',
                                            r'\1 static int times; if (times++ < 3) \2 }\n'),
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--rounds', type=int, default=ROUNDS)
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        def ends(runtime, *change):
            """How many rounds ended with which code."""
            os.makedirs(f'{folder}/{runtime}')
            problem = copy_of_runtime(f'{folder}/{runtime}', *change)
            if problem:
                sys.exit(problem)
            program = build_loader(args.twk, f'{folder}/{runtime}', '-O1', source='children.c', build=f'{folder}/{runtime}/build.sh')
            p = subprocess.run([program, str(args.rounds)], capture_output=True, text=True)
            if p.returncode:
                sys.exit(f'children ended with {p.returncode}: {p.stderr}')
            return {int(code): int(count) for code, count in re.findall(r'^(\d+): (\d+)$', p.stdout, re.M)}

        found = ends('right')
        right = found == {0: args.rounds}
        failed += not right
        print(f'{"ok    " if right else "FAILED"} children run the code: {found}')
        bus_error = 128 + signal.SIGBUS
        for i, (name, change) in enumerate(MISTAKES.items()):
            found = ends(f'mistake_{i}', *change)
            # Nothing else may go wrong.
            noticed = bus_error in found and set(found) <= {0, bus_error}
            failed += not noticed
            print(f'{"ok    " if noticed else "MISSED"} {name}: {found}')
    print(f'{failed} failed')
    return min(failed, 1)


if __name__ == '__main__':
    sys.exit(main())
