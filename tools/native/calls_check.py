#!/usr/bin/env python3
"""Programs that call functions of C, with the small library in tools/native/calls/values.

    tools/native/calls_check.py [--builds O0,O2,types,check]

What a program prints, and the errors at calls with their traces, in each build and with a collection at every allocation. Declarations
that do not fit the header, which clang has to refuse at their line in the Twinkle file. What the
commands say that cannot build such a program. The projects of the guide docs/calling-c.md, as they stand there. And mistakes in the functions around the calls, each
of which one of these programs has to notice.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, ON_NODE, ROOT, copy_of_runtime, difference, jobs, natively, often, outcome

# And each call in tasks is long at once, so what is given to C and what comes back is in memory of its own.
BUILDS = {**BUILDS, 'long calls': ['-O2', '-DTW_LONG_CALLS', '-DTW_CHECK_STOPS', '-DTW_THREADS=3', '-DTW_RANGES=2']}
VALUES = f'{HERE}/calls/values'
FITS = 'which does not fit into'
# The argument of errors.tw, and what the error says.
ERRORS = {
    'int8 high': f'c.next_int8: x is 128, {FITS} CInt8 (int8_t of C)',
    'int8 low': f'c.next_int8: x is -129, {FITS} CInt8 (int8_t of C)',
    'uint8 high': f'c.next_uint8: x is 256, {FITS} CUInt8 (uint8_t of C)',
    'uint8 low': f'c.next_uint8: x is -1, {FITS} CUInt8 (uint8_t of C)',
    'short': f'c.next_short: x is 32768, {FITS} CShort (short of C)',
    'ushort': f'c.next_ushort: x is 65536, {FITS} CUShort (unsigned short of C)',
    'int high': f'c.next_int: x is 2147483648, {FITS} CInt (int of C)',
    'int low': f'c.next_int: x is -2147483649, {FITS} CInt (int of C)',
    'uint': f'c.next_uint: x is 4294967296, {FITS} CUInt (unsigned of C)',
    'ulong': f'c.next_ulong: x is -1, {FITS} CULong (unsigned long of C)',
    'uint64': f'c.next_uint64: x is -1, {FITS} CUInt64 (uint64_t of C)',
    'size': f'c.next_size: x is -1, {FITS} CSize (size_t of C)',
    'float': f'c.half_float: x is 1e+39, {FITS} CFloat (float of C)',
    'large result': f'c.next_uint64: the result is 9223372036854775808 in C, {FITS} Int',
    'zero': 'c.length_of: text has a zero inside, where the text would end for C',
    'zero in an option': 'c.length_or_null: text has a zero inside, where the text would end for C',
    'second zero': 'c.longer: b has a zero inside, where the text would end for C',
    'null pointer': 'c.counter_must: the result is null in C. If that can be, declare it as `Counter?`',
    'null text': 'c.never_nothing: the result is null in C. If that can be, declare it as `String?`',
    'null out': 'c.open_counter_always: c is null in C. If that can be, declare it as `Counter?`',
    'not utf8': 'c.not_utf8: the result is not UTF-8',
    'negative length': 'Buffer.new: negative size',
    'large length': 'Buffer.new: size too large',
    'null address': 'c.never_nothing_at: the result is null in C. If that can be, declare it as `Address?`',
}
# A name, a line in a block for things.h, the call, and what clang has to say about the line. Without a message, the
# declaration fits, and the same way of testing has to accept it.
DECLARATIONS = [
    ('right', 'fn next_int(x: CInt) Int', 'c.next_int(1)', None),
    ('no such function', 'fn next_imt(x: CInt) Int', 'c.next_imt(1)', 'undeclared identifier|undeclared function'),
    ('no such name after from', 'fn next(x: CInt) Int from "nxt"', 'c.next(1)', 'undeclared identifier|undeclared function'),
    ('too few parameters', 'fn next_int() Int', 'c.next_int()', 'too few arguments'),
    ('too many parameters', 'fn next_int(x: CInt, y: CInt) Int', 'c.next_int(1, 2)', 'too many arguments'),
    ('Int for an int', 'fn next_int(x: Int) Int', 'c.next_int(1)', 'loses integer precision'),
    ('CLong for an int', 'fn next_int(x: CLong) Int', 'c.next_int(1)', 'loses integer precision'),
    ('CInt for an unsigned', 'fn next_uint(x: CInt) Int', 'c.next_uint(1)', 'changes signedness'),
    ('CUInt for an int', 'fn next_int(x: CUInt) Int', 'c.next_int(1)', 'changes signedness'),
    ('Int for a size_t', 'fn next_size(x: Int) Int', 'c.next_size(1)', 'changes signedness'),
    ('Float for a float', 'fn half_float(x: Float) Float', 'c.half_float(1.0)', 'loses floating-point precision'),
    ('Float for an int', 'fn next_int(x: Float) Int', 'c.next_int(1.0)', 'floating-point to integer|turns floating'),
    ('Int for a double', 'fn half(x: Int) Float', 'c.half(1)', 'may lose precision'),
    ('a double as Int', 'fn half(x: Float) Int', 'c.half(1.0)', 'turns floating|floating-point to integer'),
    ('a pointer as Int', 'fn counter_new(x: CInt) Int', 'c.counter_new(1)', 'pointer to integer'),
    ('a text as Int', 'fn greeting() Int', 'c.greeting()', 'pointer to integer'),
    ('a number as String', 'fn next_int(x: CInt) String', 'c.next_int(1)', 'integer to pointer'),
    ('a number as pointer', 'fn next_int(x: CInt) Counter', 'c.next_int(1)', 'integer to pointer'),
    ('a pointer as String', 'fn counter_new(x: CInt) String', 'c.counter_new(1)', 'incompatible pointer'),
    ('nothing as Int', 'fn do_nothing() Int', 'c.do_nothing()', "'void'"),
    ('Int for a pointer', 'fn counter_free(x: Int)', 'c.counter_free(1)', 'integer to pointer'),
    ('String for a pointer', 'fn counter_free(x: String)', 'c.counter_free("")', 'incompatible pointer'),
    ('String for a number', 'fn next_int(x: String) Int', 'c.next_int("")', 'pointer to integer'),
    ('String for text that C may change', 'fn free_text(x: String)', 'c.free_text("")', 'discards qualifiers'),
    ('the wrong pointer', 'fn named_value(x: Counter) Int', 'c.named_value(c.counter_new(1))', 'incompatible pointer'),
    ('out for a value', 'fn next_int(out x: CInt) Int', 'c.next_int()', 'pointer to integer'),
    ('no out for a pointer', 'fn divide(a: CInt, b: CInt, q: CInt, r: CUInt)', 'c.divide(1, 1, 1, 1)', 'integer to pointer'),
    ('out of the wrong size', 'fn divide(a: CInt, b: CInt, out q: Int, out r: CUInt)', 'c.divide(1, 1)', 'incompatible pointer'),
    ('out of the wrong sign', 'fn divide(a: CInt, b: CInt, out q: CInt, out r: CInt)', 'c.divide(1, 1)', 'integer types with different sign'),
    ('out of the wrong sign beside a text', 'fn mixed(a: String, out n: CInt) Int', 'c.mixed("")', 'integer types with different sign'),
    ('out of the wrong pointer', 'fn open_counter(a: String, out n: Named?) Int from "open_counter"', 'c.open_counter("")',
     'incompatible pointer'),
    ('Buffer for a number', 'fn next_int(x: Buffer) Int', 'c.next_int(buffer.new(8))', 'pointer to integer'),
    ('no such type', 'type Lost from "lost"\n  fn make(x: CInt) Lost from "counter_new"', 'c.make(1)',
     'undeclared identifier|unknown type'),
    ('no such header', None, 'c.none()', 'file not found'),
]
# A name, the file, what is there, what comes in its place, the argument of errors.tw that notices it, or None for main.tw,
# and what shows it: a line that is printed, or an error.
MISTAKES = [
    ('no copy of a text from C', 'twinkle_calls.h', r'size_t length = strlen\(text\);', 'size_t length = strlen(text) / 2;', None,
     None, 'c.greeting: the result is not UTF-8'),
    ('a number that does not fit', 'calls', r'tw_does_not_fit\(p0, "int8_t"[^;]*;', ';', 'int8 high',
     b'-127', None),
    ('a zero in a text', 'twinkle_calls.h', r'length && memchr', '0 && memchr', 'zero',
     b'1', None),
    ('a large result', 'twinkle_calls.h', r'n > INT64_MAX', '0', 'large result',
     b'-9223372036854775808', None),
    ('a large float', 'twinkle_calls.h', r'__builtin_isinf\(f\) &&', '0 &&', 'float',
     b'Infinity', None),
    ('a null pointer', 'twinkle_calls.h', r'if \(!nullable\) tw_is_null\(function, value, type\);', '', 'null pointer',
     None, 'the program touched memory that it does not have'),
    ('a null text', 'twinkle_calls.h', r'if \(!nullable\) \*problem = [^;]*;', '', 'null text',
     b'', None),
    ('text that is not UTF-8', 'twinkle_calls.h', r'!tw_is_utf8\([^)]*\)[^)]*\)', '0', 'not utf8',
     b'a\xff', None),
    ('copies that stay', 'calls', r'free\(\(void \*\)c\d+\);', '', 'leaks',
     b'false', None),
    # What somebody else would write into the memory after that.
    ('copies that go too early', 'calls', r'((?:const char \*problem\d = 0;\s*|#line.*\s*)*tw_ref r\d = tw_text_from_c.*\n)((?:#line.*\n|_Pragma.*\n)*)#line.*\nfree\(\(void \*\)c0\);',
     r'memset((void *)c0, 63, strlen(c0));\n\1\2', None,
     '["grüße", "unsigned", "abc", "???"]'.encode(), None),
    # In the library.
    ('the zero at the end comes along', 'calls', r'= strlen\(', '= 1 + strlen(', None,
     '[97, 255, 0]'.encode(), None),
    ('a bare address', 'twinkle_calls.h', r'struct tw_pointer \*p = [^;]*;\n  p->at = at;\n  return \(tw_ref\)p;', 'return (tw_ref)at;', None,
     None, 'the program touched memory that it does not have'),
    ('Bool from the low bits', 'twinkle_calls.h', r'tw_signed_truth\(int64_t n\) \{ return n != 0; \}',
     'tw_signed_truth(int64_t n) { return (unsigned char)n != 0; }', None,
     b'[false, true, false, false]', None),
]


def projects_of_guide():
    """The projects in docs/calling-c.md: their files, and what the program prints. Each begins with its twinkle.toml, and before a file stands its name."""
    with open(f'{ROOT}/docs/calling-c.md', encoding='utf-8') as f:
        blocks = re.findall(r'^(?:`([\w./]+)`|It prints):\n\n```\w+\n(.*?)^```$', f.read(), re.M | re.S)
    found = []
    for name, text in blocks:
        if name == 'twinkle.toml':
            found.append({})
        found[-1][name] = text
    return found


def run(command, **options):
    return subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          env={**os.environ, 'NO_COLOR': '1', **options.pop('environment', {})}, **options)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default=','.join(BUILDS))
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f': {problem}' if problem else ''), flush=True)

    def compare(got, want):
        for name, a, b in zip(('prints', 'error', 'exit code'), got, want):
            if a != b:
                return difference(name, a, b)

    with open(f'{VALUES}/expected.txt', 'rb') as f:
        expected = f.read()

    def wanted(which):
        if which is None:
            return expected, None, 7
        if which == 'leaks':
            return b'true\n', None, 0
        return b'before\n', ERRORS[which], 1

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(8)) as pool:
        # A copy, so that nothing is written beside the sources.
        values = f'{folder}/values'
        shutil.copytree(VALUES, values)
        for name in ('main', 'errors'):
            done = run([args.twk, 'build', f'{values}/{name}.tw', '--c-files', f'{folder}/{name}_c'])
            if done.returncode:
                report(f'{name}.tw compiles', done.stderr)
                return 1

        original = f'{folder}/project'
        shutil.copytree(VALUES, original)

        def build(name, exe, *options, source=None, runtime=HERE):
            done = run([f'{runtime}/build.sh', source or f'{folder}/{name}_c', '-o', exe, *options])
            return done.stderr if done.returncode else None

        def judge(which, exe, environment):
            return compare(outcome(natively([exe, *([which] if which else [])]), environment), wanted(which))

        for name in args.builds.split(','):
            for program, cases in (('main', [None]), ('errors', [*ERRORS, 'leaks'])):
                exe = f'{folder}/{program}_{name}'
                problem = build(program, exe, *BUILDS[name])
                report(f'{name} {program}.tw builds', problem)
                if problem:
                    continue
                modes = [('', {})] + ([(' with collections', often(1))] if name != 'check' else [])
                for mode, environment in modes:
                    # The sanitizer keeps memory that was freed, and a collection at every allocation takes long there.
                    chosen = [c for c in cases if c != 'leaks' or (not mode and name in ('O0', 'O2'))]
                    for which, problem in zip(chosen, pool.map(lambda c: judge(c, exe, environment), chosen)):
                        report(f'{name}{mode} {which or "values"}', problem)

        # The generated function is on the stack in between, and not a part of the trace.
        with open(f'{values}/errors.tw') as f:
            lines = f.read().split('\n')
        last = next(n for n, line in enumerate(lines, 1) if line == '  fail(which)')
        for name in args.builds.split(','):
            for which in ERRORS:
                case = next(n for n, line in enumerate(lines) if line.startswith(f'    "{which}" =>'))
                call = next(n for n, line in enumerate(lines[case:], case + 1) if ' c.' in line or '(c.' in line)
                ended = run(natively([f'{folder}/errors_{name}', which]))
                calls = re.findall(r'^  at (.*):\d+\)$', ended.stderr, re.M)
                # Before them stand those of the library.
                calls = [c for c in calls if 'cffi.tw:' not in c and 'buffer.tw:' not in c]
                stripped = '--strip-debug' in BUILDS[name]
                want = [] if stripped else [f'fail (errors.tw:{call}', f'<script> (errors.tw:{last}']
                report(f'{name} trace of {which}', None if calls == want else f'{calls}, wanted {want}\n{ended.stderr}')

        def refused(case):
            i, (name, line, call, message) = case
            project = f'{folder}/refused_{i}'
            shutil.copytree(VALUES, project)
            os.remove(f'{project}/things.tw')
            with open(f'{project}/native/things.h', 'a') as f:
                f.write('int mixed(const char *a, unsigned *n);\n')
            header = 'native/things.h' if line else 'native/none.h'
            before = ['// Not at the first line.', 'use @std.buffer', 'use @std.buffer.{Buffer}', '',
                      f'extern "c" c from "{header}" {{', '  type Counter from "counter"', '  type Named from "struct named"',
                      '  fn counter_new(start: CInt) Counter' if line and 'fn counter_new' not in line else '',
                      '  fn unused(b: Buffer) Int']
            place = 5 if not line else len(before) + 1
            text = '\n'.join([*before, f'  {line or "fn none()"}', '}', '', call, ''])
            with open(f'{project}/main.tw', 'w') as f:
                f.write(text)
            checked = run([args.twk, 'check', f'{project}/main.tw'], environment={'CC': '/nowhere', 'PATH': '/usr/bin:/bin'})
            if checked.returncode:
                return f'twk check refuses it: {checked.stderr}{checked.stdout}'
            done = run([f'{HERE}/build.sh', f'{project}/main.tw', '-o', f'{project}/exe', '-O0'], environment={'TWK': args.twk})
            if not message:
                return done.stderr if done.returncode else None
            shown = text.split('\n')[place - 1]
            if not done.returncode or not re.search(message, done.stderr) or f'--> main.tw:{place}\n   | {shown}\n' not in done.stderr:
                return f'wanted {message} at line {place}, exit code {done.returncode}\n{done.stderr}'
            other = [n for n in re.findall(r'--> main.tw:(\d+)', done.stderr) if int(n) not in (place, place + 1)]
            return f'errors at other lines: {other}' if other else None
        for (name, *_), problem in zip(DECLARATIONS, pool.map(refused, enumerate(DECLARATIONS))):
            report(f'declaration: {name}', problem)

        # Commands that make Wasm.
        with open(f'{values}/twinkle.toml', 'a') as f:
            f.write('\n[test]\nentries = ["main.tw"]\n')
        first = 'the program uses `c.'
        for name, command in {'run': ['run', 'main.tw'], 'build': ['build', 'main.tw', '-o', 'x.wasm'],
                              'build as text': ['build', 'main.tw', '-o', 'x.wat'], 'build as a library': ['build', 'main.tw', '--lib', '-o', 'x.wasm'],
                              'wat': ['wat', 'main.tw'], 'test': ['test']}.items():
            done = run([ON_NODE, *command], cwd=values)
            good = done.returncode and first in done.stderr and '--native' in done.stderr and '--> ' in done.stderr and 'things.tw:' in done.stderr and 'cffi' not in done.stderr
            report(f'no Wasm: {name}', None if good and not os.path.exists(f'{values}/x.wasm') else f'{done.returncode} {done.stderr}')

        # What nobody calls does not count.
        with open(f'{values}/idle.tw', 'w') as f:
            f.write('use things\nfn idle() { c.do_nothing() }\nprintln("fine")\n')
        done = run([ON_NODE, 'run', 'idle.tw'], cwd=values)
        report('Wasm without the calls', None if done.stdout == 'fine\n' and not done.returncode else done.stderr)
        done = run([f'{HERE}/build.sh', f'{values}/idle.tw', '-o', f'{values}/idle', '-O0'], environment={'TWK': args.twk})
        report('a native program without the calls',
               done.stderr if done.returncode else compare(outcome(natively([f'{values}/idle'])), (b'fine\n', None, 0)))

        # Declarations of the library alone. They are no reason for a section [c].
        alone = f'{folder}/alone'
        os.makedirs(alone)
        with open(f'{alone}/main.tw', 'w') as f:
            f.write('use @std.cffi\ncopies := [cffi.bytes_until_zero]\nprintln(copies.len())\n')
        with open(f'{alone}/twinkle.toml', 'w') as f:
            f.write('[project]\nname = "alone"\n')
        done = run([ON_NODE, 'run', 'main.tw'], cwd=alone)
        good = done.returncode and '`strlen`' in done.stderr and 'of C through `@std.cffi`' in done.stderr and '--native' in done.stderr
        report('no Wasm: a function of the library', None if good else f'{done.returncode} {done.stdout}{done.stderr}')
        done = run([f'{HERE}/build.sh', f'{alone}/main.tw', '-o', f'{alone}/exe', '-O0'], environment={'TWK': args.twk})
        report('a function of the library without [c]',
               done.stderr if done.returncode else compare(outcome(natively([f'{alone}/exe'])), (b'1\n', None, 0)))

        def with_config(text):
            with open(f'{values}/twinkle.toml', 'w') as f:
                f.write(f'[project]\nname = "values"\n{text}')
            return run([f'{HERE}/build.sh', f'{values}/main.tw', '-o', f'{values}/exe', '-O0'], environment={'TWK': args.twk})
        files = 'files = ["native/things.c", "native/deeper/peak.c"]\n'
        for name, text, message in [
                ('no section', '', 'this project does not say that it uses C'),
                ('no such file', '[c]\nfiles = ["native/none.c"]\n', 'native/none.c, which twinkle.toml lists'),
                ('no such library', f'[c]\n{files}libraries = ["there_is_none"]\n', 'there_is_none'),
                ('a library', f'[c]\n{files}libraries = ["m"]\n', None)]:
            done = with_config(text)
            good = (done.returncode != 0 and message in done.stderr) if message else done.returncode == 0
            report(f'twinkle.toml with {name}', None if good else f'{done.returncode} {done.stderr}')

        guide = projects_of_guide()
        report('the guide has projects', None if len(guide) == 2 and all('' in project for project in guide) else str(guide))
        for i, project in enumerate(guide):
            prints = project.pop('')
            for name, text in project.items():
                path = f'{folder}/guide_{i}/{name}'
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(text)
            done = run([f'{HERE}/build.sh', f'{folder}/guide_{i}/main.tw', '-o', f'{folder}/guide_{i}/program'], environment={'TWK': args.twk})
            report(f'project {i + 1} of the guide', done.stderr if done.returncode else compare(outcome(natively([f'{folder}/guide_{i}/program'])), (prints.encode(), None, 0)))

        # Without a script, and with the runtime that is inside the compiler. In another folder than the project.
        if not os.environ.get('NATIVE_TARGET'):
            done = run([args.twk, 'build', 'project/main.tw', '--native', '-o', 'direct'], cwd=folder,
                       environment={'TWINKLE_STORE': f'{folder}/direct_store'})
            report('twk alone', done.stderr if done.returncode else compare(outcome([f'{folder}/direct']), wanted(None)))

        # The store has to notice what is not among the files of the program.
        with open(f'{values}/native/things.c') as f:
            source = f.read()
        with open(f'{values}/native/things.c', 'w') as f:
            f.write(source.replace('"grüße"', '"hello"'))
        problem = with_config(f'[c]\n{files}').stderr
        got = outcome(natively([f'{values}/exe']))
        report('a change in a C file', problem or compare(got, (expected.replace('grüße'.encode(), b'hello'), None, 7)))
        with open(f'{values}/native/things.h', 'a') as f:
            f.write('#undef TWICE\n#define TWICE(x) ((x) * 3)\n')
        problem = with_config(f'[c]\n{files}').stderr
        got = outcome(natively([f'{values}/exe']))
        report('a change in a header', problem or (None if b'\n63\n' in got[0] else str(got)))

        def mistake(case):
            i, (name, file, pattern, instead, which, line, error) = case
            runtime, program = f'{folder}/runtime_{i}', 'errors' if which else 'main'
            source = f'{folder}/mistake_{i}_c'
            shutil.copytree(f'{folder}/{program}_c', source)
            if file == 'calls':
                copy_of_runtime(runtime)
                count = 0
                for f in os.listdir(source):
                    if f.startswith('calls_'):
                        with open(f'{source}/{f}') as c:
                            text, n = re.subn(pattern, instead, c.read())
                        count += n
                        with open(f'{source}/{f}', 'w') as c:
                            c.write(text)
                problem = None if count else 'the text to change is not there'
            else:
                problem = copy_of_runtime(runtime, file, pattern, instead)
            exe = f'{folder}/mistake_{i}'
            problem = problem or build(program, exe, *BUILDS['O0'], source=source, runtime=runtime)
            if problem:
                return problem
            environment = often(1) if name == 'a bare address' else {}
            got = outcome(natively([exe, *([which] if which else [])]), environment)
            if not compare(got, wanted(which)):
                return 'nobody notices'
            # Another error, or a line that is not right for another reason, says nothing about this mistake.
            return None if got[1] == error and (line is None or line in got[0].split(b'\n')) else f'shows {got}'
        for name in ('main', 'errors'):
            shutil.rmtree(f'{folder}/{name}_c')
            run([args.twk, 'build', f'{original}/{name}.tw', '--c-files', f'{folder}/{name}_c'])
        for (name, *_), problem in zip(MISTAKES, pool.map(mistake, enumerate(MISTAKES))):
            report(f'mistake: {name}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
