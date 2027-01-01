#!/usr/bin/env python3
"""Programs with tasks as our own machine code, run from memory.

    tools/native/machine_code_tasks.py [--seeds N] [--programs N] [--mistakes]

- Every kind of loop and of circle of calls gives its turn to others (turns/works.tw, see turn_check.py). The runtime counts the checks then, and the
  code calls it at each of them. Without the checks no kind may do that, so each of them depends on its own.
- One kind also gives its turn away by the clock, with the checks that a program really has.
- Random programs with tasks (tools/program_fuzz/turns.py) print the same for every order of turns, also while stacks and objects move.
- On eight threads: parallel/meet.tw and outside.tw print the same as with Wasm, which has one thread. The runtime looks at its threads all the time
  there, as in parallel_check.py, and with `often checked` it collects at every range of memory.

`--mistakes` puts mistakes into the code generator, which these programs have to notice. Only on macOS with arm64.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, NOT_RUN, ROOT, SHARE_SOON, jobs, moving, no_machine_code, outcome
from machine_code_programs import build_make
from turn_check import KINDS, LONG_ENOUGH, SECONDS, SHORT

sys.path.insert(0, f'{HERE}/machine_code')
from loader import build_loader  # noqa: E402
from machine_code_check import changed_compiler  # noqa: E402
sys.path.insert(0, f'{ROOT}/tools/program_fuzz')
import turns as random_programs  # noqa: E402

LOADERS = {
    'short': SHORT,
    # With a single range nearly each turn moves a stack.
    'moving': ['-DTW_TASK_SEED', '-DTW_DEBUG', '-DTW_RANGES=1'],
    'clock': ['-DTW_THREADS=1'],
    'threads': ['-DTW_THREADS=8', '-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS', *SHARE_SOON],
}
MEET = ['without room', 'little room', 'much room', 'tree', 'circle', 'cells', 'values', 'ends', 'closing', 'one for all', 'work']
OUTSIDE = ['files', 'programs', 'sleepers', 'two sleepers', 'names', 'closed by others', 'among short turns', 'everything']
CALLS = 'compiler/codegen/native/calls.tw'
INLINE = 'compiler/codegen/native/inline.tw'
MISTAKES = [
    ('one check is enough for a whole loop', (CALLS, 'rounds_in_piece := 4096', 'rounds_in_piece := (1 << 63) - 1')),
    ('a function in place of a call has no checks', (INLINE, 'for s in b.steps {\n    s.span =', 'for s in b.steps.filter(fn(s) { s.op != .Check }) {\n    s.span =')),
    ('a loop ends with its first piece', (CALLS, '.Either(is_less, x, y)', '.Either(is_less, y, x)')),
]


class Programs:
    """The programs of a folder, as code and with the runtimes that can run it."""

    def __init__(self, twk, folder, make):
        self.twk, self.folder, self.make = twk, folder, make

    def add(self, name, source, checks=''):
        subprocess.run([*self.make, source, f'{self.folder}/{name}', *([checks] if checks else [])], check=True)

    def run(self, loader, name, arguments=(), environment={}):
        printed, error, code = outcome([f'{self.folder}/{loader}', 'run', f'{self.folder}/{name}.code', f'{self.folder}/{name}.plan', *arguments], environment)
        return printed.decode() if code == 0 else f'exit code {code}: {error}'


def seeds(n):
    return [{'TW_TASK_SEED': str(seed)} for seed in range(1, n + 1)]


def turns(programs):
    """What each kind of loop says with some seeds."""
    with ThreadPoolExecutor(jobs(4)) as pool:
        return dict(zip(KINDS, pool.map(lambda k: {programs.run('short', 'works', [k, LONG_ENOUGH], s).strip() for s in seeds(8)}, KINDS)))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--seeds', type=int, default=10, help='for each random program')
    p.add_argument('--programs', type=int, default=8)
    p.add_argument('--count', type=int, default=1000, help='how much the programs with threads do')
    p.add_argument('--mistakes', action='store_true')
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    failed = 0

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {str(got)[:600]}, wanted {str(want)[:600]}'), flush=True)

    with tempfile.TemporaryDirectory() as folder:
        for name, options in LOADERS.items():
            if args.mistakes and name != 'short':
                continue
            os.makedirs(f'{folder}/{name}_files')
            os.replace(build_loader(args.twk, f'{folder}/{name}_files', *options), f'{folder}/{name}')
        works = f'{HERE}/turns/works.tw'
        if args.mistakes:
            for name, change in MISTAKES:
                with tempfile.TemporaryDirectory() as copy:
                    changed_compiler(copy, [change])
                    programs = Programs(args.twk, folder, [args.twk, 'run', f'{copy}/boot/tests/make_whole_program.tw', '--'])
                    programs.add('works', works, 'counted')
                    said = turns(programs)
                expect(f'mistake noticed: {name}', any(s != {'turn'} for s in said.values()), True)
            return 1 if failed else 0

        build_make(args.twk, folder)
        programs = Programs(args.twk, folder, [f'{folder}/make'])
        programs.add('works', works, 'counted')
        for kind, said in turns(programs).items():
            expect(f'{kind}: others get a turn', said, {'turn'})
        programs.add('works', works, 'none')
        for kind, said in turns(programs).items():
            expect(f'mistake noticed: {kind} without a check', said, {'no turn'})
        programs.add('works', works)
        expect('others get a turn with the clock', programs.run('clock', 'works', ['range', SECONDS]).strip(), 'turn')

        for k in range(args.programs):
            wanted = random_programs.generate(k)[0]
            with open(f'{folder}/random{k}.tw', 'w') as f:
                f.write(wanted.files['main'])
            programs.add(f'random{k}', f'{folder}/random{k}.tw', 'counted')
            said = [programs.run('moving', f'random{k}', environment={**s, **(moving(997) if n % 2 else {})}) for n, s in enumerate(seeds(args.seeds))]
            expect(f'random program {k} in every order', {s.strip() for s in said}, {wanted.want.printed.strip()})

        cases = {**dict.fromkeys(MEET, 'meet'), **dict.fromkeys(OUTSIDE, 'outside')}
        for name in ('meet', 'outside'):
            programs.add(name, f'{HERE}/parallel/{name}.tw')
        for n, (case, name) in enumerate(cases.items()):
            count = str(args.count if name == 'meet' else 2)
            printed, error, code = outcome([args.twk, 'run', f'{HERE}/parallel/{name}.tw', '--', case, count, f'{folder}/place{n}'])
            expect(f'Wasm, {case}', (error, code, bool(printed)), (None, 0, True))
            for mode, environment in {'': {}, ', often checked': moving('range')}.items():
                expect(f'8 threads{mode}, {case}', programs.run('threads', name, [case, count, f'{folder}/place{n}{bool(mode)}'], environment), printed.decode())
    print(f'{failed} failed' if failed else 'all as wanted')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
