#!/usr/bin/env python3
"""Turns that end although the task could go on (boot/compiler/codegen/c/checks.tw, tools/native/twinkle_turns.h).

    tools/native/turn_check.py [--seeds N] [--programs N]

Every kind of loop and of circle of calls has to give its turn to others. Most of this counts checks instead of time: a
program with -DTW_TASK_SEED ends its turns after a random number of them, and the number of the seed says which. That a turn
also ends by the clock is the same for all of them, so one kind shows it. Then random programs with tasks (tools/program_fuzz/turns.py) do the same with many seeds.

Needs about 40 s of processor time.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, builder, copy_of_runtime, jobs, natively, often, outcome, read_c, write_c

sys.path.insert(0, f'{ROOT}/tools/program_fuzz')
import turns as random_programs

PIECE = 4096
# So short that a few pieces are enough.
SHORT = ['-DTW_TASK_SEED', '-DTW_LONGEST_TURN=4']
LONG_ENOUGH = str(6 * PIECE)
# For more than one task that works.
LONGER = str(60 * PIECE)
KINDS = re.findall(r'^    "(\w+)" => work_', open(f'{HERE}/turns/works.tw').read(), re.M)
# For the clock: some seconds of work, of which only a program needs more than a moment where turns never end.
SECONDS = str(2**33)
# A name, the file of the runtime, the change, and the program, its arguments and seed that show it.
MISTAKES = [
    ('nobody looks for those who wait for the outside', 'twinkle_loop.c', r'if \(tw_outside && tw_outside->pause\(\)\) return;', '',
     'outside', [LONGER], 'too late'),
    # The one that is lost can also be the top level. Then nothing is printed.
    ('a task is lost when another one is next', 'twinkle_loop.c', r'before->next = t->next;', 'before->next = t->next->next;',
     'order', [], 'fewer letters'),
    ('a check does nothing', 'twinkle_turns.c', r'\n    tw_let_others_go\(\);', '', 'works', ['range', LONG_ENOUGH], 'no turn'),
    ('one check is enough for a whole loop', 'twinkle.h', r'#define TW_PIECE 4096', '#define TW_PIECE INT64_MAX',
     'works', ['range', LONG_ENOUGH], 'no turn'),
]
# The same for the thread that looks at the clock, without a seed. With one thread, since others need no turn to end where there are more.
CLOCK = ['-O2', '-DTW_THREADS=1']
WITH_THE_CLOCK = [
    ('nobody is asked to end a turn', 'twinkle_turns.c', r'if \(stack && others_wait && now == t->turns_seen\) .*;', ''),
    ('the thread that looks at the clock never starts', 'twinkle_tasks.c', r'tw_watch_turns\(\);', ''),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--seeds', type=int, default=40, help='for each random program')
    p.add_argument('--programs', type=int, default=8)
    args = p.parse_args()
    failed = 0

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        def to_c(source, name):
            subprocess.run([builder(args.twk), 'build', source, '--c-files', f'{folder}/{name}_c'], check=True, capture_output=True)

        def build(name, out, options, runtime=HERE):
            subprocess.run([f'{runtime}/build.sh', f'{folder}/{name}_c', '-o', f'{folder}/{out}', *options], check=True,
                           env={**os.environ, 'TWK': args.twk})

        def run(out, arguments=(), environment={}):
            return outcome(natively([f'{folder}/{out}', *arguments]), environment)

        def said(out, arguments=(), seed=None, **environment):
            printed, errors, code = run(out, arguments, {**({} if seed is None else {'TW_TASK_SEED': str(seed)}), **environment})
            return printed.decode().strip() if code == 0 else f'exit code {code}: {errors}'

        for name in ('works', 'outside', 'order'):
            to_c(f'{HERE}/turns/{name}.tw', name)
            build(name, name, ['-O2', *SHORT])
        build('works', 'works_in_time', CLOCK)
        build('outside', 'outside_in_time', CLOCK)

        # A few turns have to end before the work does.
        kinds = {k: pool.submit(lambda k: {said('works', [k, LONG_ENOUGH], seed) for seed in range(1, 9)}, k) for k in KINDS}
        for k in KINDS:
            expect(f'{k}: others get a turn', kinds[k].result(), {'turn'})
        expect('a time comes while others work', {said('outside', [LONGER], seed) for seed in range(1, 9)}, {'in time'})
        expect('others get a turn with the clock', said('works_in_time', ['range', SECONDS]), 'turn')
        expect('a time comes while others work, with the clock', said('outside_in_time', [SECONDS]), 'in time')

        # The place of each turn is random, but not from one run to the next.
        orders = [said('order', seed=seed) for seed in range(1, 21)]
        expect('a seed does the same again', [said('order', seed=seed) for seed in range(1, 21)], orders)
        expect('other seeds do something else', len(set(orders)) > 15, True)
        expect('nothing is lost', {''.join(sorted(o)) for o in orders}, {''.join(c * 12 for c in 'abcd')})
        expect('without a seed the turns are those of Wasm', said('order'), ''.join(c * 12 for c in 'abcd'))

        # The code that shows errors is compiled without the options of the program.
        to_c(f'{HERE}/turns/error.tw', 'error')
        build('error', 'error', ['-O2', *SHORT])
        errors = subprocess.run(natively([f'{folder}/error']), capture_output=True, text=True, env={**os.environ, 'NO_COLOR': '1'}).stderr
        expect('an error shows where it happened', re.findall(r'^  at (\w+)', errors, re.M), ['element'])

        # Without any check nobody gets a turn, whatever the kind. So each of the kinds above depends on its own.
        texts = read_c(f'{folder}/works_c')
        without = {f: t.replace('tw_check();', '') for f, t in texts.items()}
        expect('there are checks to take out', texts != without, True)
        write_c(f'{folder}/unchecked_c', without)
        build('unchecked', 'unchecked', ['-O2', *SHORT])
        unchecked = {k: pool.submit(said, 'unchecked', [k, LONG_ENOUGH], 1) for k in KINDS}
        for k in KINDS:
            expect(f'mistake noticed: {k} without a check', unchecked[k].result(), 'no turn')
        for n, (name, file, pattern, replacement, program, arguments, shows) in enumerate(MISTAKES):
            reason = copy_of_runtime(f'{folder}/runtime{n}', file, pattern, replacement)
            if reason:
                expect(f'mistake noticed: {name}', reason, 'the change')
                continue
            build(program, f'mistake{n}', ['-O2', *SHORT], f'{folder}/runtime{n}')
            got = {said(f'mistake{n}', arguments, seed) for seed in range(1, 9)}
            # The tests above want the right answer with every seed. With a turn of one check even these can give it.
            noticed = any(re.fullmatch('[abcd]*', g) and len(g) < len(orders[0]) for g in got) if shows == 'fewer letters' else shows in got
            expect(f'mistake noticed: {name}', noticed or got, True)
        for n, (name, file, pattern, replacement) in enumerate(WITH_THE_CLOCK):
            reason = copy_of_runtime(f'{folder}/clock{n}', file, pattern, replacement)
            if not reason:
                build('works', f'works_clock{n}', CLOCK, f'{folder}/clock{n}')
            expect(f'mistake noticed: {name}', reason or said(f'works_clock{n}', ['range', SECONDS]), 'no turn')

        # The same result for every order. A second time with a collection at many allocations.
        def random_program(k):
            wanted = random_programs.generate(k)[0]
            with open(f'{folder}/random{k}.tw', 'w') as f:
                f.write(wanted.files['main'])
            to_c(f'{folder}/random{k}.tw', f'random{k}')
            # Every other one with a single range, so that nearly each turn moves a stack.
            build(f'random{k}', f'random{k}', ['-O1', '-DTW_DEBUG', '-DTW_TASK_SEED', *(['-DTW_RANGES=1'] if k % 2 else [])])
            wrong = []
            for seed in range(args.seeds):
                got = said(f'random{k}', seed=seed, **(often(997) if seed % 4 == 0 else {}))
                if got != wanted.want.printed.strip():
                    wrong.append((seed, got))
            return wrong
        for k, wrong in enumerate(pool.map(random_program, range(args.programs))):
            expect(f'random program {k} with {args.seeds} seeds', wrong[:3], [])
    print(f'{failed} failed' if failed else 'all as wanted')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
