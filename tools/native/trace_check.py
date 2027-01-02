#!/usr/bin/env python3
"""The trace of an error that ends a native program, compared line by line with the one on Wasm: the programs of
tools/native/traces with every kind of error, in functions of the prelude, closures, generic functions, tasks and several files, and
with a stack that runs out. How it is found is in docs/design/native-backend.md.

    tools/native/trace_check.py [--builds O0,O2,check]

And what a program shows whose source is not there any more, one without positions, and one without
memory. Then mistakes in the runtime and in the tables, which one of the programs has to show.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, IN_ORDER, LIMIT, ON_NODE, ROOT, copy_of_runtime, jobs, limited, natively, not_killed, often, read_c

TWK = os.environ.get('TWK', f'{ROOT}/target/twk')
TRACES = f'{HERE}/traces'
# An overflow fills a stack of 1 GB, which a container has no memory for. Elsewhere they have the size that programs get.
SMALL_STACKS = ['-DTW_STACK_SIZE=67108864'] if os.environ.get('NATIVE_TARGET') else []
OPTIONS = {**{name: [*BUILDS[name], *SMALL_STACKS] for name in ('O0', 'O2')}, 'check': ['--check', IN_ORDER]}
# The arguments of each program, which choose an error.
CASES = {
    'traps.tw': ['divide', 'rest', 'pick', 'negative', 'large vector', 'put', 'byte', 'sum', 'difference', 'product',
                 'negated', 'quotient', 'counted', 'error', 'missing key', 'not a number',
                 'first of two', 'second of two', 'capacity', 'letters'],
    'callers.tw': ['map', 'sort', 'fold', 'iterator', 'closure', 'generic', 'generic numbers', 'defer', 'in defer', 'tail calls',
                   'last calls', 'other shape', 'loop of calls', 'each other', 'recursion', 'question of a loop', 'deep', 'deep in turns',
                   'put in place', 'put in place by turns',
                   'library', 'library with its own error', 'without a pattern', 'too deep', 'deep before', 'default of a field'],
    'in_place.tw': ['first call', 'second call', 'second call, in the second', 'in a loop', 'behind a loop', 'an argument that nobody reads',
                    'the last call', 'one in the other',
                    'the last call of a function in place', 'in a function value', 'in a task', 'in a task of a task'],
    'indexes.tw': ['behind the end', 'before the start', 'of a shorter vector', 'getting shorter', 'the next one', 'the same twice', 'letters'],
    'unbound.tw': ['a text', 'its length', 'a longer text', 'a vector', 'an argument', 'a field', 'kept', 'an option', 'an enum', 'a function',
                   'a dict', 'a cell', 'a tuple', 'a part of a record', 'the same', 'nothing', 'no use', 'a number', 'a float', 'a flag', 'a byte', 'behind a check',
                   'by a function value', 'in a closure', 'in a task'],
    'does_not_fit.tw': ['a sum', 'a difference', 'a product', 'a negated number', 'the first of two', 'the second of two', 'in a loop', 'not used',
                        'in a function value', 'at the top', 'in a task', 'in a task that nobody waits for', 'caught'],
    'tasks.tw': ['awaited', 'awaited twice', 'awaited late', 'not awaited', 'caught', 'in the program', 'overflow',
                 'caught overflow', 'closed channel', 'nobody left'],
    'deadlocks.tw': ['alone', 'a task waits first', 'the program waits first', 'after a yield', 'a task ends last',
                     'the program has ended', 'for each other', 'after sleeping'],
    'overflow.tw': [''],
    'files/main.tw': [''],
    'top_level/main.tw': [*json.load(open(f'{TRACES}/top_level/cases.json'))],
}
# The functions of some traces: here the optimizer moves code, and does it for both backends.
FUNCTIONS = {
    ('callers.tw', 'put in place'): ['pick', '<script>'],
    ('callers.tw', 'library'): ['cut', '<script>'],
    # Of `default Filled.amount`, the first word.
    ('callers.tw', 'default of a field'): ['invert', 'default', 'filled', '<script>'],
    ('callers.tw', 'library with its own error'): ['seen', '<script>'],
}
# Here Wasm has no trace: V8 has the calls of whoever runs, and nobody does when the last task has ended. Natively it is the one that stopped last
# among those that still wait. The functions, without what a line of the source needs around it.
ONLY_NATIVE = {('deadlocks.tw', 'a task ends last'): ['receive', '<script>']}
# A program of several files in C, and a small function that each of them has a copy of.
MANY = 400
SEVERAL_FILES = """use @std.proc

fn invert(n: Int) Int {
  // The line of the error is not the first one.
  100 / n
}

""" + ''.join(f"""fn step_{i}(xs: Vector<Int>, n: Int) Int {{
  sum := {i}
  for x, at in xs {{
    sum = if x % {i + 2} == 0 {{ sum + at * n }} else {{ sum - x }}
    println("step {i}: ${{sum}}")
  }}
  sum + invert(n - 3)
}}

""" for i in range(MANY)) + 'case proc.args()[1] {\n' + ''.join(
    f'  "{i}" => println("${{step_{i}([1, 2, 3], 3)}}"),\n' for i in range(MANY)) + '  _ => {},\n}\n'
OUT_OF_MEMORY = 'error: out of memory'
STRIPPED = '  (no Twinkle stack trace available)\n'
# A name, options, the change, and a program with the case that shows it. `calls` is a change of the assembly before
# `twk` reads it, `table` one behind it, and `renderer` one of the C that shows errors.
MISTAKES = [
    ('clang makes one call out of two', 'O2', 'twinkle.h', r'__attribute__\(\(nomerge\)\)', '__attribute__((flatten))', 'traps.tw', 'first of two|second of two'),
    ('clang gives up frames', 'O2', 'twinkle.h', r'(#define TW_KEEPS_FRAME) __attribute__.*', r'\1', 'callers.tw', 'each other'),
    ('a call that was put in place counts as one of its caller', 'O2', 'calls', r' twinkle/[^ ]* @\[( twinkle/.*)$', r'\1', 'callers.tw', 'generic|recursion'),
    ('each call has the line before it', 'O2', 'table', r'^(\t\.uleb128 \(.*tw\d+-.*\)\*\d\+)([1-6])$',
     lambda m: f'{m[1]}{int(m[2]) - 1}', 'callers.tw', 'defer|closure'),
    ('no call says that it is in another function than the one before', 'O2', 'table', r'^(\t\.uleb128 \(.*tw\d+-.*\)\*\d\+7,\d+),\d+$',
     lambda m: f'{m[1]},1', 'callers.tw', 'generic|recursion|closure'),
    ('an error loses its trace on the way out of a task', 'O2', 'twinkle_tasks.c', r'  memcpy\(e->message \+ length, trace->at, size\);',
     '  memset(e->message + length, 0, size);', 'tasks.tw', 'awaited'),
    ('waiting for a task gives the trace of who waits', 'O2', 'twinkle_tasks.c', r'(  struct tw_trace trace = trace_of\(f\);\n)(?=  if \(is_spawned)',
     r'\1  tw_trace_calls(&trace, __builtin_frame_address(0), TW_STATE);\n', 'tasks.tw', 'awaited twice'),
    ('a deadlock has the trace of the first one that waits', 'O2', 'twinkle_loop.c', r't->stopped > last->stopped', 't->stopped < last->stopped', 'deadlocks.tw', 'the program waits first'),
    ('the innermost frame is lost', 'O2', 'twinkle_trace.c', r'add_returns\(trace, frame, stack, 0\);',
     'add_returns(trace, **(void *const *const *)frame, stack, 0);', 'traps.tw', 'error|divide'),
    ('an overflow has the calls of its handler', 'O0', 'twinkle_trace.c', r'add_returns\(trace, \(const uint64_t \*\)frame,',
     'add_returns(trace, __builtin_frame_address(0),', 'overflow.tw', ''),
    ('a program goes on after a failed `try`', 'O2', 'twinkle_trace.c', r'if \(__atomic_load_n\(&failed_try, __ATOMIC_ACQUIRE\)\) .*', '', 'top_level/main.tw', 'a value'),
    ('an exit in a `defer` hides a failed `try`', 'O2', 'twinkle_host.h', r'\n  tw_end_after_try\(\);', '', 'top_level/main.tw', 'an exit in a defer'),
    ('an error in a `defer` hides a failed `try`', 'O2', 'twinkle_trace.c', r'if \(f\) message = .*', '', 'top_level/main.tw', 'an error in a defer'),
    ('what shows errors replaces the tables', 'O2', 'twinkle_trace.c', r'(  renderer->run\(\);)', r'  tw_program = *renderer;\n\1', 'traps.tw', 'divide'),
    ('a program does without its colors', 'O2', 'renderer', r'NO_COLOR', 'NO_COLOUR', 'traps.tw', 'divide'),
]


def shown(command, colors=False, environment={}, feed=None):
    """What the program prints, all of what it writes for errors, and its exit code."""
    environment = {'TW_HEAP_MB': '2000', **os.environ, 'NO_COLOR': '' if colors else '1', **environment}
    p = subprocess.run(limited(command, LIMIT), capture_output=True, stdin=subprocess.DEVNULL, env=environment, timeout=20 * LIMIT)
    not_killed(p.returncode, command)
    return p.stdout.decode(errors='replace'), p.stderr.decode(errors='replace'), p.returncode


def wrong_names(what, text, program, case):
    """The function in each line of a trace is the one that its place is in, also if the optimizer moved the code."""
    problems = []
    names = re.findall(r'^  at (\S+)', text, re.M)
    if names != FUNCTIONS.get((program, case), names):
        problems.append(f'{what}: the functions are {names}')
    for name, file, line in re.findall(r'^  at (\S+) \((\S+\.tw):(\d+):\d+\)$', text, re.M):
        if name == '$combined_init':
            continue  # it calls the statements of one module after the other, and has no place of its own
        with open(f'{TRACES}/{file}') as f:
            before = f.read().split('\n')[:int(line)]
        # What is in a function is indented, and so are the lines of a long statement outside.
        outside = [l for l in before if re.match(r'\w', l)]
        start = re.match(r'(?:pub )?fn (\w+)', outside[-1])
        if name not in (start[1] if start else '<script>', '<closure>'):
            problems.append(f'{what}: line {line} of {file} is not in {name}')
    return problems


def differences(what, got, want):
    if got == want:
        return []
    texts = [f'{out}{err}(exit code {code})'.replace('\n', '\n      ') for out, err, code in (got, want)]
    return [f'{what}\n    native\n      {texts[0]}\n    wanted\n      {texts[1]}']


class DoesNotCompile(Exception):
    pass


class Check:
    def __init__(self, folder, builds, pool):
        self.folder, self.builds, self.pool = folder, builds, pool
        self.wasm, self.one_asks = {}, threading.Lock()
        with open(f'{folder}/several.tw', 'w') as f:
            f.write(SEVERAL_FILES)
        shutil.copy(f'{TRACES}/twinkle.toml', folder)

    def native(self, source, name, options, script=f'{HERE}/build.sh', environment={}):
        exe = f'{self.folder}/{re.sub(chr(92) + "W", "_", source)}_{name}'
        p = subprocess.run([script, source, '-o', exe, *options], capture_output=True, text=True,
                           env={**os.environ, 'TWK': TWK, **environment})
        if p.returncode:
            raise DoesNotCompile(f'{source} {name} does not compile\n{p.stderr[:3000]}')
        return exe

    def on_wasm(self, source, root, cases):
        """What `twk run` shows for each of the cases, but with the program compiled only once."""
        with self.one_asks:
            if source not in self.wasm:
                wasm = f'{self.folder}/{re.sub(chr(92) + "W", "_", source)}.wasm'
                subprocess.run([TWK, 'build', source, '-o', wasm], check=True, stdout=subprocess.DEVNULL)
                out, err, code = shown([ON_NODE, 'run', f'{TRACES}/cases.tw', '--', wasm, root, *cases])
                outs, errs = out.split('\0'), err.split('\0')
                assert code == 0 and len(outs) == 2 * len(cases) + 1 and len(errs) == len(cases) + 1, (source, out, err)
                self.wasm[source] = {case: (outs[2 * i], errs[i], int(outs[2 * i + 1])) for i, case in enumerate(cases)}
            return self.wasm[source]

    def wanted(self, program, case):
        return self.on_wasm(f'{TRACES}/{program}', TRACES, CASES[program])[case]

    def compared(self, program, build):
        """The differences of all cases of a program, with and without many collections."""
        exe = self.native(f'{TRACES}/{program}', build, OPTIONS[build])
        problems = []
        for case in CASES[program]:
            if build == 'check' and 'overflow' in program + case:
                continue  # the sanitizer ends the program by itself
            for mode, environment in {'': {}, ' with collections': often(1)}.items():
                if mode and build == 'check':
                    continue  # it has no collector
                got = shown(natively([exe, case]), False, environment)
                want = self.wanted(program, case)
                if names := ONLY_NATIVE.get((program, case)):
                    found = re.findall(r'^  at (\S+)', got[1], re.M)
                    problems += [] if found == names else [f'{program} {case}, {build}{mode}: the functions are {found}']
                    got, want = [(out, err.split('\n')[0], code) for out, err, code in (got, want)]
                problems += differences(f'{program} {case}, {build}{mode}', got, want)
            problems += wrong_names(f'{program} {case}, {build}', got[1], program, case)
        if build == 'check':
            return problems
        case = CASES[program][0]
        problems += differences(f'{program} {case}, {build}, with colors', shown(natively([exe, case]), True),
                                shown([ON_NODE, 'run', f'{TRACES}/{program}', '--', case], True))
        return problems

    def several_files(self, build):
        """A copy of a function shows the same line as the function."""
        source, c = f'{self.folder}/several.tw', f'{self.folder}/several_{build}'
        subprocess.run([TWK, 'build', source, '--c-files', c], check=True, stdout=subprocess.DEVNULL)
        copies = [f for f, text in read_c(c).items() if re.search(r'^#line 1 "twinkle/.*\nTW_COPY .*__invert', text, re.M)]
        exe = self.native(c, build, OPTIONS[build])
        problems = [] if len(copies) > 1 else [f'several files, {build}: copies of the function are only in {copies}']
        for case, want in self.on_wasm(source, self.folder, [str(case) for case in range(0, MANY, MANY // 8)]).items():
            assert 'at invert (several.tw:5:3)' in want[1], want
            problems += differences(f'several files {case}, {build}', shown(natively([exe, case])), want)
        return problems

    def without_source(self, build):
        """The source goes away while the program runs, so that neither backend finds it."""
        texts = []
        for name in 'native', 'wasm':
            project = f'{self.folder}/gone_{build}_{name}/project'
            os.makedirs(project)
            for f in 'waits.tw', 'twinkle.toml':
                shutil.copy(f'{TRACES}/{f}', project)
            source = f'{project}/waits.tw'
            command = natively([self.native(source, build, OPTIONS[build])]) if name == 'native' else [ON_NODE, 'run', source]
            p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 env={**os.environ, 'NO_COLOR': '1'})
            first = p.stdout.readline()
            os.remove(source)
            out, err = p.communicate(timeout=1200)
            texts.append((first + out, err, p.returncode))
        problems = differences(f'without its source, {build}', *texts)
        if 'waits.tw:' not in texts[0][1]:
            problems.append(f'without its source, {build}: no position\n{texts[0][1]}')
        return problems

    def stripped(self, build):
        """No positions, no names, and the same text as a stripped program on Wasm."""
        exe = self.native(f'{TRACES}/traps.tw', f'{build}_stripped', [*OPTIONS[build], '--strip-debug'])
        problems = differences(f'stripped, {build}', shown(natively([exe, 'divide'])),
                               ('before divide\n', f'error: divide by zero\n{STRIPPED}', 1))
        problems += differences(f'stripped, {build}, with colors', shown(natively([exe, 'divide']), True),
                                ('before divide\n', f'\x1b[31;1merror\x1b[0m: \x1b[1mdivide by zero\x1b[0m\n{STRIPPED}', 1))
        with open(exe, 'rb') as f:
            if b'traps.tw' in f.read():
                problems.append(f'stripped, {build}: the name of the source is still there')
        return problems

    def without_memory(self, build):
        exe = self.native(f'{TRACES}/memory.tw', build, OPTIONS[build])
        out, err, code = shown(natively([exe]), False, {'TW_HEAP_MB': '48'})
        if out == 'before\n' and code == 1 and err.startswith(OUT_OF_MEMORY) and re.search(
                r'^  at grow \(memory\.tw:5:\d+\)\n  at <script> \(memory\.tw:14:8\)\n\Z', err, re.M):
            return []
        return [f'without memory, {build}\n{out}{err}(exit code {code})']

    def one_renderer(self):
        """The program that shows errors is compiled once, whatever the options are, also if objects come from malloc."""
        self.native(f'{TRACES}/traps.tw', 'renderer', OPTIONS['O0'])
        exe = f'{self.folder}/other_options'
        p = subprocess.run([f'{HERE}/build.sh', f'{TRACES}/traps.tw', '-o', exe, '-O1', '-DTW_ALLOC_MALLOC', f'-DRUN_{os.getpid()}', '--verbose'],
                           capture_output=True, text=True, env={**os.environ, 'TWK': TWK})
        if p.returncode or 'compiled ' not in p.stderr or 'renderer/' in p.stderr:
            return [f'other options compile the renderer again, or nothing\n{p.stderr[:3000]}']
        return differences('objects from malloc', shown(natively([exe, 'divide'])), self.wanted('traps.tw', 'divide'))

    def without_renderer(self):
        """If showing the error fails as well, its message is still there, and nothing goes round in circles."""
        problems = []
        for number, (pattern, replacement) in enumerate([
                (r'\(size_t\)1 << 30', '(size_t)1 << 12'),  # its memory is full
                (r'  renderer->run\(\);', '  tw_trap("again");'),
                (r'  renderer->run\(\);', '  *(volatile char *)(tw_start_of_stack(TW_STATE) - 1) = 0;')]):  # its stack is full
            copy = f'{self.folder}/no_renderer_{number}'
            reason = copy_of_runtime(copy, 'twinkle_trace.c', pattern, replacement)
            if reason:
                return [f'without the renderer: {reason}']
            exe = self.native(f'{TRACES}/tasks.tw', f'no_renderer_{number}', OPTIONS['O2'], f'{copy}/build.sh')
            problems += differences(f'without the renderer {number}', shown(natively([exe, 'awaited'])),
                                    ('before awaited\n', f'error: divide by zero\n{STRIPPED}', 1))
        return problems

    def overflow_of_two(self, build):
        """Where the stack ends depends on the size of the frames. But no call can be missing, or be there twice."""
        exe = self.native(f'{TRACES}/overflow_of_two.tw', build, OPTIONS[build])
        problems = []
        for command in natively([exe]), [ON_NODE, 'run', f'{TRACES}/overflow_of_two.tw']:
            out, err, code = shown(command)
            calls = re.findall(r'^  (?:at (\w+) \(overflow_of_two\.tw:[37]:\d+\)|\.\.\. (.*))$', err, re.M)
            names = [name for name, _ in calls[:-1]]
            # The innermost call stands alone if the stack ended in another place of its function.
            if not (code == 1 and err.startswith('error: stack overflow\n') and len(names) in (2, 3)
                    and {*names} == {'large', 'small'} and all(a != b for a, b in zip(names, names[1:]))
                    and calls[-1][1] == 'the same 2 calls over and over'):
                problems.append(f'two functions that use up the stack, {build}: {command}\n{out}{err}(exit code {code})')
        return problems

    def noticed(self, number, mistake):
        name, build, file, pattern, replacement, program, cases = mistake
        copy = f'{self.folder}/mistake_{number}'
        environment = {}
        if file in ('calls', 'table', 'renderer'):
            # Between the steps, only the C compiler sees the files. Its objects must not get into the store of everybody.
            reason = copy_of_runtime(copy)
            environment = {'CC': f'{copy}/cc', 'NATIVE_STORE': f'{copy}/store'}
            with open(environment['CC'], 'w') as f:
                f.write(f'#!{sys.executable}\n{CHANGE}')
            os.chmod(environment['CC'], 0o755)
            with open(f'{copy}/number', 'w') as f:
                f.write(str(number))
        else:
            reason = copy_of_runtime(copy, file, pattern, replacement)
        if reason:
            return [f'the mistake "{name}": {reason}']
        exe = self.native(f'{TRACES}/{program}', f'mistake_{number}', OPTIONS[build], f'{copy}/build.sh', environment)
        for case in cases.split('|'):
            if shown(natively([exe, case])) != self.wanted(program, case):
                return []
        return [f'nobody notices the mistake "{name}"']


# Stands for clang, and changes a file on the way as MISTAKES says.
CHANGE = f'''import os, re, shutil, subprocess, sys
sys.dont_write_bytecode = True
sys.path.insert(0, {HERE!r})
from trace_check import MISTAKES
with open(os.path.dirname(sys.argv[0]) + '/number') as f:
    _, _, stage, pattern, replacement, _, _ = MISTAKES[int(f.read())]

def change(file):
    with open(file) as f:
        text = re.sub(pattern, replacement, f.read(), flags=re.M)
    with open(file, 'w') as f:
        f.write(text)

words = sys.argv[1:]
source = words[words.index('-c') + 1] if '-c' in words else ''
if stage == 'table' and source.endswith('.s.c'):
    change(source[:-2])
elif stage == 'renderer' and source.startswith('renderer/'):
    change(source)
real = ['zig', 'cc', '-fno-sanitize=undefined'] if shutil.which('zig') else ['clang']
code = subprocess.run([*real, *words]).returncode
if stage == 'calls' and '-S' in words and code == 0:
    change(words[words.index('-o') + 1])
sys.exit(code)
'''


def attempt(part, *arguments):
    try:
        return part(*arguments)
    except DoesNotCompile as e:
        return [str(e)]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # With zig there is no sanitizer for addresses, and what other systems have as clang can be too old.
    here = sys.platform == 'darwin' and not os.environ.get('NATIVE_TARGET')
    p.add_argument('--builds', default='O0,O2,check' if here else 'O0,O2')
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        check = Check(folder, args.builds.split(','), pool)
        work = []
        for build in check.builds:
            work += [(check.compared, program, build) for program in CASES]
            work += [(check.without_source, build), (check.stripped, build), (check.several_files, build)]
            if build != 'check':
                work += [(check.without_memory, build), (check.overflow_of_two, build)]
        work += [(check.one_renderer,), (check.without_renderer,)]
        work += [(check.noticed, *m) for m in enumerate(MISTAKES)]
        problems = [p for found in pool.map(lambda w: attempt(*w), work) for p in found]
    for problem in problems:
        print(problem)
    print(f'traces: {len(problems)} problems')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
